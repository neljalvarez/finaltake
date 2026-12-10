"""HTTP API end-to-end: upload -> processing -> timeline -> exports.

Runs the real pipeline with the bundled offline recogniser (pocketsphinx), so
it does not need a model download.
"""
import io
import time

import pytest
from fastapi.testclient import TestClient

from fixtures import HAVE_TTS, build, write_wav
from finaltake.api import app

client = TestClient(app)


def _wait(pid, timeout=180):
    t0 = time.time()
    seen = set()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/projects/{pid}").json()["job"]
        if j.get("stage"):
            seen.add(j["stage"])
        if j.get("state") in ("done", "error", "cancelled"):
            return j, seen
        time.sleep(0.2)
    raise AssertionError("timeout")


def test_health():
    r = client.get("/api/health").json()
    assert r["ok"] and "youtube" in r["presets"]


def test_rejects_bad_files():
    r = client.post("/api/projects", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 415
    r = client.post("/api/projects", files={"file": ("x.wav", b"", "audio/wav")})
    assert r.status_code == 422
    r = client.post("/api/projects", files={"file": ("x.mp3", b"\x00garbage" * 200, "audio/mpeg")})
    assert r.status_code == 422
    r = client.post("/api/projects", files={"file": ("../../etc/passwd.wav", b"RIFFxxxx", "audio/wav")})
    assert r.status_code == 422


def test_path_traversal_and_bad_ids():
    assert client.get("/api/projects/../../etc").status_code == 404
    assert client.get("/api/projects/abc").status_code == 404
    assert client.get("/api/projects/" + "a" * 32 + "/exports/x.wav").status_code == 404


@pytest.mark.skipif(not HAVE_TTS, reason="needs espeakng-loader for the fixture audio")
def test_silent_audio_is_reported(tmp_path):
    import numpy as np
    f = tmp_path / "silence.wav"
    write_wav(f, np.zeros(48000 * 2, dtype=np.float32))
    pid = client.post("/api/projects", files={"file": ("silence.wav", f.read_bytes(), "audio/wav")}).json()["id"]
    job, _ = _wait(pid)
    assert job["state"] == "error" and "No speech" in job["error"]


@pytest.mark.skipif(not HAVE_TTS, reason="needs espeakng-loader for the fixture audio")
def test_full_workflow(tmp_path):
    a, _ = build("Transistors are tiny switches. <3.0> They turn on and off very quickly. <2.0> "
                 "Memory holds numbers for the processor.")
    f = tmp_path / "take.wav"
    write_wav(f, a)
    r = client.post("/api/projects", files={"file": ("My Voiceover.wav", f.read_bytes(), "audio/wav")},
                    data={"preset": "youtube", "script_text": "Transistors are tiny switches."})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    job, seen = _wait(pid)
    assert job["state"] == "done", job
    assert [h["key"] for h in job["history"]] == ["prepare", "vad", "transcribe", "retakes", "pacing", "edits", "preview"]
    an = client.get(f"/api/projects/{pid}/analysis").json()
    assert an["transcript"]["words"], "recogniser returned words"
    assert an["script"]["sentences"]
    assert client.get(f"/api/projects/{pid}/peaks").json()["data"]
    assert client.get(f"/api/projects/{pid}/audio/preview").status_code == 200

    tl = client.post(f"/api/projects/{pid}/timeline", json={"preset": "youtube"}).json()
    assert tl["edited_duration"] < tl["original_duration"] - 3
    assert "script_coverage" in tl
    # state persistence
    assert client.put(f"/api/projects/{pid}/state", json={"preset": "natural", "state": {"bypass": True}}).json()["saved"]
    assert client.get(f"/api/projects/{pid}/state").json()["state"]["bypass"] is True
    full = client.post(f"/api/projects/{pid}/timeline", json={"state": {"bypass": True}}).json()
    assert abs(full["edited_duration"] - full["original_duration"]) < 1e-3

    for fmt in ("mp3", "wav", "m4a", "srt", "txt", "json"):
        r = client.post(f"/api/projects/{pid}/export", json={"preset": "youtube", "format": fmt, "normalize": fmt == "wav"})
        assert r.status_code == 200, (fmt, r.text)
        body = r.json()
        if fmt in ("mp3", "wav", "m4a"):
            assert abs(body["duration"] - tl["edited_duration"]) < 0.08
        d = client.get(body["url"])
        assert d.status_code == 200 and len(d.content) > 10
        assert "FinalTake" in d.headers.get("content-disposition", "")

    # add a script afterwards (re-analysis without re-transcribing)
    r = client.post(f"/api/projects/{pid}/script", data={"script_text": "Memory holds numbers for the processor."})
    assert r.status_code == 200 and r.json()["script"]["sentences"][0]["text"].startswith("Memory")

    assert client.delete(f"/api/projects/{pid}").json()["deleted"]
    assert client.get(f"/api/projects/{pid}").status_code == 404


@pytest.mark.skipif(not HAVE_TTS, reason="needs espeakng-loader for the fixture audio")
def test_cancel(tmp_path):
    a, _ = build(" ".join(["Engineers test chips carefully. <0.4>"] * 40))
    f = tmp_path / "long.wav"
    write_wav(f, a)
    pid = client.post("/api/projects", files={"file": ("long.wav", f.read_bytes(), "audio/wav")}).json()["id"]
    for _ in range(100):
        j = client.get(f"/api/projects/{pid}").json()["job"]
        if j.get("state") == "running":
            break
        time.sleep(0.05)
    client.post(f"/api/projects/{pid}/cancel")
    job, _ = _wait(pid)
    assert job["state"] in ("cancelled", "done")
