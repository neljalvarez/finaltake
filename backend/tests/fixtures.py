"""Synthetic speech fixtures with exact word timings.

Each word is synthesised separately with eSpeak NG (via the `espeakng-loader`
wheel, no system install needed), trimmed, and placed at a known position.
This gives real audio (for VAD, pacing, cut-accuracy and rendering tests)
plus a ground-truth transcript, so the editing logic can be tested
independently of any speech recogniser.
"""
from __future__ import annotations

import ctypes
import re
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

from finaltake.transcribe import Transcript, Word

SR = 48000

try:
    import espeakng_loader

    _lib = ctypes.cdll.LoadLibrary(espeakng_loader.get_library_path())
    _ESPEAK_SR = _lib.espeak_Initialize(0x02, 0, espeakng_loader.get_data_path().encode(), 0)
    _buf: list[np.ndarray] = []
    _CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)

    def _cb(wav, n, _ev):
        if n > 0:
            _buf.append(np.ctypeslib.as_array(wav, shape=(n,)).copy())
        return 0

    _cbf = _CB(_cb)
    _lib.espeak_SetSynthCallback(_cbf)
    _lib.espeak_SetVoiceByName(b"en-us")
    HAVE_TTS = _ESPEAK_SR > 0
except Exception:  # pragma: no cover
    HAVE_TTS = False


@lru_cache(maxsize=512)
def _say(word: str) -> np.ndarray:
    _buf.clear()
    t = word.encode()
    _lib.espeak_Synth(t, len(t) + 1, 0, 0, 0, 0x01, None, None)
    _lib.espeak_Synchronize()
    a = np.concatenate(_buf).astype(np.float32) / 32768.0 if _buf else np.zeros(0, np.float32)
    a = resample_poly(a, 320, 147).astype(np.float32)  # 22050 -> 48000
    # trim leading / trailing silence
    env = np.abs(a)
    idx = np.flatnonzero(env > 0.01)
    if len(idx):
        a = a[max(0, idx[0] - 48): idx[-1] + 48]
    return a * 0.5


_PAUSE = re.compile(r"^<(\d+(?:\.\d+)?)>$")


def build(text: str, word_gap: float = 0.07, sentence_gap: float = 0.45, noise_db: float | None = None,
          gain_db: float = 0.0, lead: float = 0.4, tail: float = 0.4, seed: int = 0):
    """Build audio + ground-truth words. `<1.5>` inserts 1.5 s of silence."""
    pieces: list[np.ndarray] = [np.zeros(int(lead * SR), np.float32)]
    t = lead
    words: list[Word] = []
    toks = text.split()
    for k, tok in enumerate(toks):
        m = _PAUSE.match(tok)
        if m:
            s = float(m.group(1))
            pieces.append(np.zeros(int(s * SR), np.float32))
            t += s
            continue
        spoken = re.sub(r"[^\w']", "", tok) or tok
        if spoken.endswith(("-")):
            spoken = spoken[:-1]
        a = _say(spoken)
        if tok.endswith(("—", "-")):
            a = a[: int(len(a) * 0.6)]  # cut off mid-word
            a[-240:] *= np.linspace(1, 0, 240, dtype=np.float32)
        words.append(Word(tok, t, t + len(a) / SR, 0.95, len(words)))
        pieces.append(a)
        t += len(a) / SR
        nxt = toks[k + 1] if k + 1 < len(toks) else ""
        if not _PAUSE.match(nxt or "x"):
            g = sentence_gap if tok.endswith((".", "?", "!", "...", "—")) else word_gap
            pieces.append(np.zeros(int(g * SR), np.float32))
            t += g
    pieces.append(np.zeros(int(tail * SR), np.float32))
    audio = np.concatenate(pieces)
    audio *= 10 ** (gain_db / 20)
    if noise_db is not None:
        rng = np.random.default_rng(seed)
        audio = audio + rng.normal(0, 10 ** (noise_db / 20), len(audio)).astype(np.float32)
    return audio.astype(np.float32), words


def write_wav(path: Path, audio: np.ndarray, sr: int = SR):
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def transcript(words: list[Word]) -> Transcript:
    return Transcript([Word(w.text, w.start, w.end, w.prob, w.index) for w in words], "en", "fixture", "ground-truth",
                      True)
