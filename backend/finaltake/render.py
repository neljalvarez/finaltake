"""Render the edited voiceover from the edit decision list.

Segments are read from the memory-mapped 48 kHz master (so hour-long files do
not need to fit in RAM), joined with short equal-power crossfades at every cut,
then encoded with FFmpeg. Optional processing (high-pass, noise reduction,
loudness normalisation) is applied only when the user asks for it.
"""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import numpy as np

from .audio import WORK_SR, AudioError, open_master

EDGE_FADE_S = 0.005
FORMATS = {
    "wav": {"ext": "wav", "mime": "audio/wav"},
    "mp3": {"ext": "mp3", "mime": "audio/mpeg"},
    "m4a": {"ext": "m4a", "mime": "audio/mp4"},
}


class RenderCancelled(Exception):
    pass


def render_raw(workdir: Path, channels: int, segments: list[dict], out_raw: Path,
               cancel: threading.Event | None = None, progress=None) -> dict:
    """Write float32 interleaved PCM for the edited timeline. Returns peak and length."""
    m = open_master(workdir, channels)
    total = len(m)
    sr = WORK_SR
    peak = 0.0
    written = 0
    tail = np.zeros((0, channels), dtype=np.float32)
    max_hold = int(0.07 * sr)
    total_src = sum(s["src_end"] - s["src_start"] for s in segments) or 1.0
    done = 0.0
    with open(out_raw, "wb") as f:
        def emit(block: np.ndarray):
            nonlocal peak, written
            if len(block):
                peak = max(peak, float(np.abs(block).max()))
                f.write(np.ascontiguousarray(block, dtype=np.float32).tobytes())
                written += len(block)

        for i, sg in enumerate(segments):
            if cancel is not None and cancel.is_set():
                raise RenderCancelled()
            a = max(0, min(total, int(round(sg["src_start"] * sr))))
            b = max(a, min(total, int(round(sg["src_end"] * sr))))
            seg = np.array(m[a:b], dtype=np.float32)
            if i == 0:
                k = min(len(seg), int(EDGE_FADE_S * sr))
                if k and sg["src_start"] > 0.001:
                    seg[:k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
            x = int(round(sg.get("xfade_in", 0) * sr))
            x = min(x, len(seg), len(tail))
            if x > 0:
                t = np.linspace(0, np.pi / 2, x, dtype=np.float32)[:, None]
                mixed = tail[len(tail) - x:] * np.cos(t) + seg[:x] * np.sin(t)
                emit(tail[: len(tail) - x])
                emit(mixed)
                seg = seg[x:]
            else:
                emit(tail)
            hold = min(max_hold, len(seg))
            emit(seg[: len(seg) - hold])
            tail = seg[len(seg) - hold:]
            done += sg["src_end"] - sg["src_start"]
            if progress:
                progress(done / total_src)
        if len(tail):
            k = min(len(tail), int(EDGE_FADE_S * sr))
            if k and segments and segments[-1]["src_end"] < total / sr - 0.001:
                tail = tail.copy()
                tail[len(tail) - k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
            emit(tail)
    return {"peak": peak, "frames": written, "duration": written / sr}


def encode(raw: Path, channels: int, out_path: Path, fmt: str, *, bitrate: int = 192, sample_rate: int = 48000,
           normalize: bool = False, denoise: bool = False, highpass: bool = False, peak: float = 1.0,
           bit_depth: int = 16) -> None:
    if fmt not in FORMATS:
        raise AudioError(f"Unsupported export format: {fmt}")
    if sample_rate not in (22050, 32000, 44100, 48000):
        raise AudioError("Unsupported sample rate")
    filters = []
    if highpass:
        filters.append("highpass=f=80")
    if denoise:
        filters.append("afftdn=nf=-28:nr=10")
    if normalize:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    elif peak > 0.995:
        # Clipping protection: crossfades of loud material can exceed full scale.
        filters.append(f"volume={0.98 / peak:.5f}")
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y",
            "-f", "f32le", "-ar", str(WORK_SR), "-ac", str(channels), "-i", str(raw)]
    if filters:
        args += ["-af", ",".join(filters)]
    args += ["-ar", str(sample_rate)]
    if fmt == "wav":
        args += ["-c:a", "pcm_s24le" if bit_depth == 24 else "pcm_s16le"]
    elif fmt == "mp3":
        args += ["-c:a", "libmp3lame", "-b:a", f"{int(bitrate)}k"]
    elif fmt == "m4a":
        args += ["-c:a", "aac", "-b:a", f"{int(bitrate)}k", "-movflags", "+faststart"]
    args.append(str(out_path))
    p = subprocess.run(args, capture_output=True, timeout=3600, check=False)
    if p.returncode != 0:
        raise AudioError("Encoding failed: " + p.stderr.decode(errors="replace")[-300:])
