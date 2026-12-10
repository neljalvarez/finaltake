"""Build the landing-page before/after demo with FinalTake's own engine.

The sample is an original script recorded with a synthetic voice (eSpeak NG),
so it is free to ship. Word timings come from synthesis; everything after that
(detection, pacing, rendering) is the real FinalTake pipeline.

    python scripts/build_demo.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

import numpy as np  # noqa: E402

from finaltake import audio, pipeline, render, storage, vad  # noqa: E402
from finaltake.engine.timeline import build_timeline, resolve_settings  # noqa: E402
from fixtures import build, transcript, write_wav  # noqa: E402

TEXT = ("So, um, a computer is basically a... <0.9> A computer is basically a very fast calculator. <2.4> "
        "It adds numbers billions of times per sec— <0.5> It adds numbers billions of times per second. "
        "Wait, let me say that again. <1.1> It adds numbers billions of times every second. <2.2> "
        "And that, uh, is the whole trick.")

OUT = ROOT / "frontend" / "public" / "demo"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    a, words = build(TEXT, word_gap=0.09, sentence_gap=0.5)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "exports").mkdir()
        src = d / "original.wav"
        write_wav(src, a)
        info = audio.prepare(src, d, 1)
        storage.write_json(d / "project.json", {"name": "demo.wav", "stored_name": src.name, **info})
        env = audio.energy_envelope(audio.load_mono16k(d))
        np.save(d / "env.npy", env)
        an = pipeline.analyze(d, transcript(words), env, vad.profile(env), None, None, info)
        t = build_timeline(an, resolve_settings("youtube"), {}, env)
        raw = d / "r.f32"
        ri = render.render_raw(d, 1, t["segments"], raw)
        render.encode(raw, 1, OUT / "cleaned.mp3", "mp3", bitrate=96, sample_rate=44100, peak=ri["peak"])
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-b:a", "96k", "-ar", "44100",
                        str(OUT / "original.mp3")], check=True)
        peaks = audio.waveform_peaks(d, per_second=40)
    edit_by_id = {e["id"]: e for e in an["edits"]}
    data = {
        "original_duration": t["original_duration"],
        "edited_duration": t["edited_duration"],
        "peaks_per_second": 40,
        "peaks": peaks["data"],
        "segments": t["segments"],
        "words": [
            {
                "text": w["text"], "start": w["start"], "end": w["end"],
                "removed": tw["removed"],
                "category": (edit_by_id[tw["source"]]["category"] if tw["source"] in edit_by_id else None),
                "out_start": tw.get("out_start"),
            }
            for w, tw in zip(an["transcript"]["words"], t["words"])
        ],
        "edits": [{"category": e["category"], "reason": e["reason"]} for e in an["edits"]
                  if t["edit_status"][e["id"]]["applied"]],
    }
    (OUT / "demo.json").write_text(json.dumps(data))
    print(json.dumps({k: data[k] for k in ("original_duration", "edited_duration")}),
          " ".join(w["text"] for w in data["words"] if not w["removed"]))


if __name__ == "__main__":
    main()
