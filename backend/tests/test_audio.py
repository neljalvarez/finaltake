"""Audio-level tests: pacing, cut accuracy, rendering, exports (spec section 18).

Uses synthetic speech with ground-truth word timings (see fixtures.py), so the
whole pipeline after transcription runs on real audio.
"""
import json
import re
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest

from fixtures import HAVE_TTS, SR, build, transcript, write_wav
from finaltake import audio, exports, pipeline, render, storage, vad
from finaltake.engine.timeline import build_timeline, resolve_settings

pytestmark = pytest.mark.skipif(not HAVE_TTS, reason="espeakng-loader not installed")


def make_project(tmp_path: Path, text: str, **kw):
    a, words = build(text, **kw)
    d = tmp_path / "proj"
    d.mkdir()
    (d / "exports").mkdir()
    src = d / "original.wav"
    write_wav(src, a)
    info = audio.prepare(src, d, 1)
    storage.write_json(d / "project.json", {"name": "test.wav", "stored_name": src.name, **info})
    env = audio.energy_envelope(audio.load_mono16k(d))
    np.save(d / "env.npy", env)
    prof = vad.profile(env)
    tr = transcript(words)
    analysis = pipeline.analyze(d, tr, env, prof, None, None, info)
    return d, a, words, analysis, env


def timeline(analysis, env, preset="youtube", state=None, **over):
    return build_timeline(analysis, resolve_settings(preset, over), state or {}, env)


def render_to_array(d, analysis, t) -> np.ndarray:
    raw = d / "exports" / "r.f32"
    render.render_raw(d, analysis["channels"], t["segments"], raw)
    return np.fromfile(raw, dtype=np.float32)


def best_match(out: np.ndarray, ref: np.ndarray, expect: float, search: float = 0.05):
    """Normalised cross-correlation of `ref` in `out` around `expect` seconds."""
    a = max(0, int((expect - search) * SR))
    b = min(len(out), int((expect + search) * SR) + len(ref))
    seg = out[a:b]
    if len(seg) < len(ref):
        return 0.0, 0.0
    best, best_off = -1.0, 0
    rn = np.linalg.norm(ref) + 1e-9
    step = 8
    for off in range(0, len(seg) - len(ref) + 1, step):
        w = seg[off: off + len(ref)]
        c = float(np.dot(w, ref) / (rn * (np.linalg.norm(w) + 1e-9)))
        if c > best:
            best, best_off = c, off
    # refine
    lo, hi = max(0, best_off - step), min(len(seg) - len(ref), best_off + step)
    for off in range(lo, hi + 1):
        w = seg[off: off + len(ref)]
        c = float(np.dot(w, ref) / (rn * (np.linalg.norm(w) + 1e-9)))
        if c > best:
            best, best_off = c, off
    return best, (a + best_off) / SR


TEXT = ("Electricity flows through the transis— <0.3> Electricity flows through the transistor, allowing it to act "
        "as a switch. <2.5> This is how computers work. Wait, let me say that again. This is how computers "
        "actually work.")


def test_cuts_do_not_truncate_words_and_keep_order(tmp_path):
    d, src, words, analysis, env = make_project(tmp_path, TEXT)
    t = timeline(analysis, env)
    kept = [w for w in t["words"] if not w["removed"]]
    texts = [analysis["transcript"]["words"][w["i"]]["text"] for w in kept]
    assert " ".join(texts) == ("Electricity flows through the transistor, allowing it to act as a switch. "
                               "This is how computers actually work.")
    out = render_to_array(d, analysis, t)
    assert abs(len(out) / SR - t["edited_duration"]) < 0.01
    last = -1.0
    for w in kept:
        ow = words[w["i"]]
        ref = src[int(ow.start * SR): int(ow.end * SR)]
        # The timeline's word start includes a few ms of edge protection (refined outwards).
        expect = w["out_start"] + (ow.start - analysis["transcript"]["words"][w["i"]]["start"])
        corr, at = best_match(out, ref, expect)
        # The whole word is present, intact, where the timeline says it is (within 3 ms).
        assert corr > 0.995, (ow.text, corr)
        assert abs(at - expect) < 0.003, (ow.text, at, expect)
        assert at > last
        last = at


def test_long_silence_shortened_short_pauses_kept(tmp_path):
    text = "Light is fast. <4.0> Sound is slow. It travels through air."
    d, src, words, analysis, env = make_project(tmp_path, text, word_gap=0.06, sentence_gap=0.3)
    t = timeline(analysis, env)
    ow = {w.text: w for w in words}
    out_w = {analysis["transcript"]["words"][w["i"]]["text"]: w for w in t["words"]}
    long_gap = out_w["Sound"]["out_start"] - out_w["fast."]["out_end"]
    assert long_gap < 0.9, long_gap  # 4 s of dead air becomes a normal pause
    assert long_gap > 0.2
    # short natural pauses between words are untouched
    for a, b in [("Sound", "is"), ("It", "travels")]:
        aw = {x["text"]: x for x in analysis["transcript"]["words"]}
        orig = aw[b]["start"] - aw[a]["end"]
        new = out_w[b]["out_start"] - out_w[a]["out_end"]
        assert abs(orig - new) < 0.005
    assert t["stats"]["dead_spaces"]["count"] >= 1
    assert t["original_duration"] - t["edited_duration"] > 3.0


def test_presets_change_pacing_not_speed(tmp_path):
    text = "One idea. <1.5> Another idea. <1.5> A third idea."
    d, src, words, analysis, env = make_project(tmp_path, text)
    durs = {p: timeline(analysis, env, p)["edited_duration"] for p in ("natural", "youtube", "fast")}
    assert durs["natural"] > durs["youtube"] > durs["fast"]
    # every word keeps its original length (no time-stretching)
    t = timeline(analysis, env, "fast")
    for w in t["words"]:
        ow = words[w["i"]]
        aw = analysis["transcript"]["words"][w["i"]]
        assert abs((w["out_end"] - w["out_start"]) - (aw["end"] - aw["start"])) < 0.002


@pytest.mark.parametrize("kw", [{"noise_db": -40, "seed": 1}, {"gain_db": -24}, {"gain_db": -18, "noise_db": -55}])
def test_noisy_and_quiet_recordings(tmp_path, kw):
    text = "Quiet rooms help. <2.0> But noise happens. <2.0> We handle both."
    d, src, words, analysis, env = make_project(tmp_path, text, **kw)
    prof = vad.profile(env)
    assert prof.snr_db > 6
    t = timeline(analysis, env)
    kept = [w for w in t["words"] if not w["removed"]]
    assert len(kept) == len(words)
    assert t["original_duration"] - t["edited_duration"] > 2.0
    out = render_to_array(d, analysis, t)
    for w in kept:
        ow = words[w["i"]]
        ref = src[int(ow.start * SR): int(ow.end * SR)]
        expect = w["out_start"] + (ow.start - analysis["transcript"]["words"][w["i"]]["start"])
        corr, at = best_match(out, ref, expect)
        assert corr > 0.97 and abs(at - expect) < 0.004, (ow.text, corr, at, expect)


def test_restore_and_take_selection(tmp_path):
    d, src, words, analysis, env = make_project(tmp_path, TEXT)
    retakes = [e for e in analysis["edits"] if e["kind"] == "retake"]
    assert len(retakes) == 2
    full = timeline(analysis, env, state={"bypass": True})
    assert abs(full["edited_duration"] - full["original_duration"]) < 1e-6
    assert not any(w["removed"] for w in full["words"])
    # restore one group only
    g = retakes[0]
    t = timeline(analysis, env, state={"takes": {g["id"]: -1}})
    assert not any(t["words"][k]["removed"] for k in range(*g["range"]))
    # choose the earlier take instead
    t2 = timeline(analysis, env, state={"takes": {retakes[1]["id"]: 0}})
    kept = " ".join(analysis["transcript"]["words"][w["i"]]["text"] for w in t2["words"] if not w["removed"])
    assert kept.endswith("This is how computers work.")
    # manual word removal and restore
    t3 = timeline(analysis, env, state={"words": {"0": "keep", "1": "keep", "2": "keep", "3": "keep", "4": "keep"}})
    assert all(not t3["words"][k]["removed"] for k in range(5))


def test_export_files_play_and_match_timeline(tmp_path):
    d, src, words, analysis, env = make_project(tmp_path, TEXT)
    t = timeline(analysis, env)
    raw = d / "exports" / "r.f32"
    info = render.render_raw(d, 1, t["segments"], raw)
    for fmt in ("wav", "mp3", "m4a"):
        out = d / "exports" / f"out.{fmt}"
        render.encode(raw, 1, out, fmt, peak=info["peak"], normalize=(fmt == "mp3"), highpass=True)
        pr = audio.probe(out)
        assert abs(pr.duration - t["edited_duration"]) < 0.08, (fmt, pr.duration, t["edited_duration"])
        # decodes cleanly end to end
        p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "null", "-"], capture_output=True)
        assert p.returncode == 0 and not p.stderr


def _srt_times(srt: str):
    def s(x):
        h, m, rest = x.split(":")
        sec, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000
    return [(s(a), s(b), txt) for a, b, txt in re.findall(r"(\S+) --> (\S+)\n(.+?)(?:\n\n|\n?$)", srt, re.S)]


def test_subtitles_are_synchronised_to_edited_audio(tmp_path):
    d, src, words, analysis, env = make_project(tmp_path, TEXT)
    t = timeline(analysis, env)
    srt = exports.to_srt(analysis, t)
    cues = _srt_times(srt)
    assert cues and cues[0][2].replace("\n", " ").startswith("Electricity flows through the transistor")
    out = render_to_array(d, analysis, t)
    for a, b, txt in cues:
        assert b <= t["edited_duration"] + 0.01
        first = txt.split()[0]
        ow = next(w for w in words if w.text == first and not t["words"][w.index]["removed"])
        ref = src[int(ow.start * SR): int(ow.end * SR)]
        expect = a + (ow.start - analysis["transcript"]["words"][ow.index]["start"])
        corr, at = best_match(out, ref, expect, search=0.03)
        assert corr > 0.995 and abs(at - expect) < 0.005, (txt, at, expect)
    assert "transis—" not in srt and "let me say" not in srt
    txt = exports.to_text(analysis, t)
    assert "Wait" not in txt
    edl = exports.to_edl(analysis, t, {"name": "x.wav"})
    json.dumps(edl)
    assert edl["retained_segments"] and edl["removed_segments"]
    assert all(r["reasons"] for r in edl["removed_segments"])


def test_render_is_cancellable(tmp_path):
    d, src, words, analysis, env = make_project(tmp_path, "Short test. <0.5> Another line.")
    t = timeline(analysis, env)
    ev = threading.Event()
    ev.set()
    with pytest.raises(render.RenderCancelled):
        render.render_raw(d, 1, t["segments"], d / "exports" / "x.f32", cancel=ev)


def test_no_clicks_at_cuts(tmp_path):
    d, src, words, analysis, env = make_project(tmp_path, TEXT)
    t = timeline(analysis, env)
    out = render_to_array(d, analysis, t)
    # sample-to-sample jumps at cut points must not exceed the largest jump present in the source speech
    max_src_jump = float(np.abs(np.diff(src)).max())
    for sg in t["segments"][1:]:
        k = int(sg["out_start"] * SR)
        win = out[max(0, k - 480): k + 960]
        assert float(np.abs(np.diff(win)).max()) <= max_src_jump + 1e-4
