"""Processing pipeline and background job runner.

Stages reported to the UI are the real stages of the work. Progress is a real
fraction where it can be measured (transcription, rendering) and `null`
(indeterminate) where it cannot.
"""
from __future__ import annotations

import logging
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import audio, storage, vad
from .config import settings
from .engine import detect as detect_mod
from .engine import script as script_mod
from .transcribe import (Cancelled, TranscriptionError, Transcript, choose_engine, finalize, pocketsphinx_available,
                         transcribe_pocketsphinx, transcribe_whisper)

log = logging.getLogger("finaltake.pipeline")

STAGES = [
    ("prepare", "Preparing audio"),
    ("vad", "Detecting speech"),
    ("transcribe", "Transcribing recording"),
    ("retakes", "Identifying repeated takes"),
    ("pacing", "Analyzing pacing"),
    ("edits", "Generating proposed edits"),
    ("preview", "Preparing audio preview"),
]

_executor = ThreadPoolExecutor(max_workers=max(1, settings.max_concurrent_jobs), thread_name_prefix="ft-job")
_cancel: dict[str, threading.Event] = {}


class JobReporter:
    def __init__(self, pid: str, d: Path):
        self.pid, self.d = pid, d
        self.state = {"state": "queued", "stage": None, "stage_index": -1, "progress": None,
                      "stages": [{"key": k, "label": l} for k, l in STAGES], "error": None,
                      "started_at": None, "finished_at": None, "updated_at": time.time(), "history": []}
        self._last_write = 0.0
        self.save(force=True)

    def save(self, force: bool = False):
        now = time.time()
        if force or now - self._last_write > 0.4:
            self.state["updated_at"] = now
            storage.write_json(self.d / "job.json", self.state)
            self._last_write = now

    def stage(self, key: str, progress: float | None = None):
        idx = [k for k, _ in STAGES].index(key)
        now = time.time()
        hist = self.state["history"]
        if hist and hist[-1].get("end") is None:
            hist[-1]["end"] = round(now, 3)
        hist.append({"key": key, "start": round(now, 3), "end": None})
        self.state.update(state="running", stage=key, stage_index=idx, progress=progress)
        self.save(force=True)

    def progress(self, p: float):
        self.state["progress"] = round(max(0.0, min(1.0, p)), 3)
        self.save()

    def finish(self, state: str, error: str | None = None):
        now = time.time()
        hist = self.state["history"]
        if hist and hist[-1].get("end") is None:
            hist[-1]["end"] = round(now, 3)
        self.state.update(state=state, error=error, finished_at=now)
        if state == "done":
            self.state.update(stage=None, stage_index=len(STAGES), progress=1.0)
        self.save(force=True)


def submit(pid: str) -> None:
    ev = threading.Event()
    _cancel[pid] = ev
    d = storage.project_dir(pid)
    rep = JobReporter(pid, d)
    _executor.submit(_run_safe, pid, d, rep, ev)


def cancel(pid: str) -> bool:
    ev = _cancel.get(pid)
    if ev:
        ev.set()
        return True
    return False


def _run_safe(pid: str, d: Path, rep: JobReporter, ev: threading.Event):
    rep.state["started_at"] = time.time()
    try:
        run(d, rep, ev)
        rep.finish("done")
    except (Cancelled, _Cancelled):
        rep.finish("cancelled", "Processing was cancelled.")
    except audio.AudioError as e:
        rep.finish("error", str(e))
    except TranscriptionError as e:
        rep.finish("error", f"Transcription failed: {e}")
    except Exception as e:  # noqa: BLE001 - report every failure honestly
        log.error("job %s failed: %s", pid, traceback.format_exc())
        rep.finish("error", f"Unexpected error: {type(e).__name__}: {e}"[:400])
    finally:
        _cancel.pop(pid, None)


class _Cancelled(Exception):
    pass


def _check(ev: threading.Event):
    if ev.is_set():
        raise _Cancelled()


def run(d: Path, rep: JobReporter, ev: threading.Event) -> None:
    meta = storage.read_json(d / "project.json")
    src = d / meta["stored_name"]

    # 1. Preparing audio
    rep.stage("prepare")
    pr = audio.probe(src)
    if pr.duration > settings.max_duration_s:
        raise audio.AudioError(f"Recording is longer than the {settings.max_duration_s // 60}-minute limit.")
    info = audio.prepare(src, d, pr.channels)
    meta.update(duration=info["duration"], channels=info["channels"], probe=pr.__dict__)
    storage.write_json(d / "project.json", meta)
    _check(ev)

    # 2. Detecting speech
    rep.stage("vad")
    x = audio.load_mono16k(d)
    env = audio.energy_envelope(x)
    np.save(d / "env.npy", env)
    prof = vad.profile(env)
    regions = vad.speech_regions(env, prof)
    speech_s = sum(b - a for a, b in regions)
    if prof.snr_db < 6 or speech_s < 0.3:
        raise audio.AudioError("No speech was detected in this recording.")
    _check(ev)

    # 3. Transcribing recording
    eng = choose_engine()
    rep.stage("transcribe", 0.0)
    tr = None
    if eng == "faster-whisper":
        try:
            tr = transcribe_whisper(d / "asr16k.wav", info["duration"], rep.progress, ev)
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001
            # e.g. the model can't be downloaded on first run (offline). In auto mode, fall back honestly.
            if settings.engine != "auto" or not pocketsphinx_available():
                raise TranscriptionError(f"Whisper could not run: {e}") from e
            log.warning("faster-whisper failed (%s); falling back to pocketsphinx", e)
            rep.progress(0.0)
            tr = transcribe_pocketsphinx(x, regions, rep.progress, ev)
            tr.notes.insert(0, f"Whisper couldn't be loaded ({type(e).__name__}), so the basic offline recognizer was used.")
    else:
        tr = transcribe_pocketsphinx(x, regions, rep.progress, ev)
    tr = finalize(tr)
    if not tr.words:
        raise TranscriptionError("no words were recognised. Check that the recording contains speech.")
    storage.write_json(d / "transcript.raw.json", tr.to_dict())
    _check(ev)

    analyze(d, tr, env, prof, rep, ev, info)

    # 7. Preparing audio preview
    rep.stage("preview")
    storage.write_json(d / "peaks.json", audio.waveform_peaks(d))


def analyze(d: Path, tr: Transcript, env: np.ndarray, prof: vad.VadProfile, rep: JobReporter | None,
            ev: threading.Event | None, info: dict | None = None) -> dict:
    """Detection + pacing analysis. Re-run cheaply when a script is added later."""
    meta = storage.read_json(d / "project.json")
    # 4. Identifying repeated takes
    if rep:
        rep.stage("retakes")
    vad.refine_word_edges(tr.words, env, prof)
    script_raw = (d / "script.txt").read_text() if (d / "script.txt").exists() else ""
    sentences = script_mod.parse_script(script_raw, meta.get("script_name") or "") if script_raw.strip() else []
    # first pass to get units, then align to the script, then detect with script context
    from .engine.text import unit_starts
    starts = unit_starts(tr.words, tr.punctuated)
    unit_map = script_mod.align_units(tr.words, [k for k, s in enumerate(starts) if s], sentences) if sentences else None
    det = detect_mod.detect(tr.words, tr.punctuated, unit_map)
    if ev:
        _check(ev)
    # 5. Analyzing pacing
    if rep:
        rep.stage("pacing")
    gaps = [round(tr.words[k + 1].start - tr.words[k].end, 3) for k in range(len(tr.words) - 1)]
    pacing = {
        "median_gap": float(np.median(gaps)) if gaps else 0.0,
        "long_gaps": int(sum(1 for g in gaps if g > 1.0)),
        "speech_rate_wpm": round(60 * len(tr.words) / max(1.0, sum(w.end - w.start for w in tr.words) + sum(
            g for g in gaps if g < 0.6)), 1),
    }
    # 6. Generating proposed edits
    if rep:
        rep.stage("edits")
    edits = det["edits"]
    if unit_map:
        edits += script_mod.off_script_edits(unit_map, tr.words, edits)
    analysis = {
        "duration": (info or meta)["duration"],
        "channels": (info or meta)["channels"],
        "transcript": tr.to_dict(),
        "edits": edits,
        "cues": det["cues"],
        "unit_starts": det["unit_starts"],
        "vad": prof.to_dict(),
        "pacing": pacing,
        "script": {"sentences": sentences, "unit_map": unit_map} if sentences else None,
        "version": 1,
    }
    storage.write_json(d / "analysis.json", analysis)
    return analysis


def reanalyze_with_script(d: Path) -> dict:
    tr = Transcript.from_dict(storage.read_json(d / "transcript.raw.json"))
    env = np.load(d / "env.npy")
    prof = vad.profile(env)
    return analyze(d, tr, env, prof, None, None)
