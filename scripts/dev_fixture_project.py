"""Developer tool: create an editor project from a synthetic recording with a ground-truth transcript.

Useful for UI work without waiting for (or downloading) a speech model. It writes
directly into the backend's data directory, so run it against a local server:

    FINALTAKE_DATA_DIR=~/.finaltake/data python scripts/dev_fixture_project.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

import numpy as np  # noqa: E402

from finaltake import audio, pipeline, storage, vad  # noqa: E402
from fixtures import build, transcript, write_wav  # noqa: E402

TEXT = (
    "Every chip starts as sand. <1.5> Engineers purify the silicon until it is... <0.8> Engineers purify the "
    "silicon until it is almost perfect. <2.5> Um, the wafer is then cut into chips. <3.0> Each chip holds "
    "billions of transistors. Wait, let me say that again. <1.0> Each chip holds billions of tiny transistors. "
    "<1.2> A transistor is a switch. A transistor is a gate. <0.6> It was fast. Really, really fast. <2.0> "
    "The CPU fetches instructions. The CPU decodes instructions. <1.8> Sorry. <0.8> Memory holds the numbers "
    "the the processor is using. <1.6> Connect the red wire... <0.7> Connect the black wire to ground. <2.0> "
    "That is the whole trick."
)


def main():
    a, words = build(TEXT)
    pid = storage.new_project_id()
    d = storage.create_project_dir(pid)
    src = d / "original.wav"
    write_wav(src, a)
    info = audio.prepare(src, d, 1)
    storage.write_json(d / "project.json", {"id": pid, "name": "Fixture - how chips are made.wav", "stored_name": src.name,
                                            "size": src.stat().st_size, "created_at": time.time(), "preset": "youtube",
                                            "script_name": None, **info})
    env = audio.energy_envelope(audio.load_mono16k(d))
    np.save(d / "env.npy", env)
    tr = transcript(words)
    tr.engine, tr.model = "ground-truth fixture", "synthetic"
    storage.write_json(d / "transcript.raw.json", tr.to_dict())
    pipeline.analyze(d, tr, env, vad.profile(env), None, None, info)
    storage.write_json(d / "peaks.json", audio.waveform_peaks(d))
    stages = [{"key": k, "label": l} for k, l in pipeline.STAGES]
    storage.write_json(d / "job.json", {"state": "done", "stage": None, "stage_index": len(stages), "progress": 1,
                                        "stages": stages, "error": None, "history": []})
    print(pid)


if __name__ == "__main__":
    main()
