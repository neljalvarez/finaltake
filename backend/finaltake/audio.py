"""Audio ingestion: validation, decoding, waveform peaks and energy envelopes.

All FFmpeg calls use argument lists (never a shell) and a `file`-only
protocol whitelist, so a crafted upload cannot make FFmpeg fetch URLs or
read playlists.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

WORK_SR = 48000  # sample rate of the master working copy used for rendering
ASR_SR = 16000  # mono copy for speech recognition and voice-activity analysis
PREVIEW_SR = 24000  # mono WAV streamed to the browser for playback
FRAME_S = 0.01  # energy envelope resolution (10 ms)

ALLOWED_FORMATS = {
    "wav", "mp3", "flac", "ogg", "matroska", "webm", "mov", "mp4", "m4a", "3gp",
    "aac", "aiff", "w64", "caf", "opus",
}
ALLOWED_EXTENSIONS = {
    ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".webm",
    ".mp4", ".mov", ".aif", ".aiff", ".caf", ".mka", ".wma",
}
_FFPROBE = ["-hide_banner", "-v", "error", "-protocol_whitelist", "file"]
_FF = ["-nostdin", *_FFPROBE]


class AudioError(Exception):
    """Raised with a user-facing message for unsupported or corrupted audio."""


@dataclass
class ProbeResult:
    duration: float
    sample_rate: int
    channels: int
    codec: str
    format_name: str


def probe(path: Path) -> ProbeResult:
    try:
        out = subprocess.run(
            ["ffprobe", *_FFPROBE, "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, timeout=60, check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise AudioError("Reading the file took too long; it may be corrupted.") from e
    if out.returncode != 0:
        raise AudioError("This file could not be read as audio. It may be corrupted or in an unsupported format.")
    info = json.loads(out.stdout or b"{}")
    fmt_names = set((info.get("format", {}).get("format_name") or "").split(","))
    if not fmt_names & ALLOWED_FORMATS:
        raise AudioError(f"Unsupported container format: {', '.join(sorted(fmt_names)) or 'unknown'}.")
    streams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise AudioError("The file contains no audio stream.")
    s = streams[0]
    dur = float(info.get("format", {}).get("duration") or s.get("duration") or 0)
    if dur <= 0.05:
        raise AudioError("The recording is empty.")
    return ProbeResult(
        duration=dur,
        sample_rate=int(s.get("sample_rate") or 0),
        channels=int(s.get("channels") or 1),
        codec=s.get("codec_name") or "unknown",
        format_name=",".join(sorted(fmt_names)),
    )


def _run_ffmpeg(args: list[str], timeout: float = 3600) -> None:
    p = subprocess.run(["ffmpeg", *_FF, "-y", *args], capture_output=True, timeout=timeout, check=False)
    if p.returncode != 0:
        msg = p.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["unknown error"]
        raise AudioError(f"Audio decoding failed: {msg[0][:200]}")


def prepare(src: Path, workdir: Path, channels: int) -> dict:
    """Decode the upload into the working copies FinalTake needs.

    The original upload is never modified.
    """
    ch = 2 if channels >= 2 else 1
    master = workdir / "master.f32"
    _run_ffmpeg(["-i", str(src), "-vn", "-ac", str(ch), "-ar", str(WORK_SR), "-f", "f32le", str(master)])
    asr = workdir / "asr16k.wav"
    _run_ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", str(ASR_SR), "-c:a", "pcm_s16le", str(asr)])
    preview = workdir / "preview.wav"
    _run_ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", str(PREVIEW_SR), "-c:a", "pcm_s16le", str(preview)])
    n = master.stat().st_size // (4 * ch)
    if n < WORK_SR * 0.05:
        raise AudioError("The recording is empty.")
    return {"channels": ch, "frames": int(n), "duration": n / WORK_SR}


def load_mono16k(workdir: Path) -> np.ndarray:
    import wave

    with wave.open(str(workdir / "asr16k.wav"), "rb") as w:
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def energy_envelope(x: np.ndarray, sr: int = ASR_SR, frame_s: float = FRAME_S) -> np.ndarray:
    """RMS energy in dBFS per 10 ms frame."""
    hop = int(sr * frame_s)
    n = len(x) // hop
    if n == 0:
        return np.full(1, -100.0, dtype=np.float32)
    frames = x[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-12)
    return (20 * np.log10(rms + 1e-9)).astype(np.float32)


def waveform_peaks(workdir: Path, per_second: int = 100) -> dict:
    """Min/max peaks for wavesurfer, computed from the 16 kHz analysis copy."""
    x = load_mono16k(workdir)
    hop = max(1, ASR_SR // per_second)
    n = len(x) // hop
    if n == 0:
        return {"per_second": per_second, "data": []}
    fr = x[: n * hop].reshape(n, hop)
    mx = np.abs(fr).max(axis=1)
    peak = float(mx.max()) or 1.0
    # Store absolute peaks scaled to 0..1 (rounded to keep the JSON small).
    return {"per_second": per_second, "data": np.round(mx / peak, 3).tolist(), "duration": len(x) / ASR_SR}


def open_master(workdir: Path, channels: int) -> np.memmap:
    m = np.memmap(workdir / "master.f32", dtype=np.float32, mode="r")
    return m.reshape(-1, channels)
