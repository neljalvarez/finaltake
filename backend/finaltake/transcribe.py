"""Speech-to-text with word-level timestamps.

Engines:
- faster-whisper (recommended): accurate, punctuated, word timestamps and
  probabilities. Runs locally; downloads the chosen model once on first use.
- pocketsphinx (fallback): fully offline with a bundled English model, no
  download needed, but noticeably less accurate and unpunctuated.

Audio never leaves the machine running the backend.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from .config import settings

log = logging.getLogger("finaltake.transcribe")

Progress = Callable[[float], None]


class Cancelled(Exception):
    pass


class TranscriptionError(Exception):
    pass


@dataclass
class Word:
    text: str  # as transcribed, including attached punctuation
    start: float
    end: float
    prob: float = 1.0
    index: int = 0

    def to_dict(self) -> dict:
        return {"i": self.index, "text": self.text, "start": round(self.start, 3),
                "end": round(self.end, 3), "prob": round(self.prob, 3)}

    @staticmethod
    def from_dict(d: dict) -> "Word":
        return Word(d["text"], d["start"], d["end"], d.get("prob", 1.0), d.get("i", 0))


@dataclass
class Transcript:
    words: list[Word]
    language: str
    engine: str
    model: str
    punctuated: bool
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"language": self.language, "engine": self.engine, "model": self.model,
                "punctuated": self.punctuated, "notes": self.notes,
                "words": [w.to_dict() for w in self.words]}

    @staticmethod
    def from_dict(d: dict) -> "Transcript":
        return Transcript([Word.from_dict(w) for w in d["words"]], d["language"], d["engine"],
                          d["model"], d["punctuated"], d.get("notes", []))


# A verbatim-style prompt nudges Whisper to keep disfluencies ("um", restarts)
# instead of silently cleaning them up, which retake detection depends on.
VERBATIM_PROMPT = "Umm, so, uh, I- I was, like, the the thing is... wait, let me say that again. Hmm."

_model_cache: dict[tuple, object] = {}
_model_lock = threading.Lock()


def whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def pocketsphinx_available() -> bool:
    try:
        import pocketsphinx  # noqa: F401
        return True
    except Exception:
        return False


def engine_status() -> dict:
    return {
        "configured": settings.engine,
        "faster_whisper": whisper_available(),
        "pocketsphinx": pocketsphinx_available(),
        "whisper_model": settings.whisper_model,
    }


def _load_whisper():
    from faster_whisper import WhisperModel

    key = (settings.whisper_model, settings.whisper_device, settings.whisper_compute_type)
    with _model_lock:
        if key not in _model_cache:
            log.info("Loading faster-whisper model %s", settings.whisper_model)
            _model_cache[key] = WhisperModel(
                settings.whisper_model, device=settings.whisper_device, compute_type=settings.whisper_compute_type
            )
        return _model_cache[key]


def transcribe_whisper(wav16k: Path, duration: float, progress: Progress, cancel: threading.Event) -> Transcript:
    model = _load_whisper()
    lang = None if settings.language == "auto" else settings.language
    segments, info = model.transcribe(
        str(wav16k),
        language=lang,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 700, "speech_pad_ms": 300},
        condition_on_previous_text=False,  # avoids Whisper "deduplicating" repeated takes
        initial_prompt=VERBATIM_PROMPT,
        beam_size=5,
    )
    words: list[Word] = []
    for seg in segments:
        if cancel.is_set():
            raise Cancelled()
        for w in seg.words or []:
            t = w.word.strip()
            if t:
                words.append(Word(t, float(w.start), float(w.end), float(w.probability)))
        progress(min(1.0, seg.end / max(duration, 0.01)))
    return Transcript(words, info.language or (lang or "en"), "faster-whisper", settings.whisper_model, True)


def transcribe_pocketsphinx(audio16k: np.ndarray, regions: list[tuple[float, float]],
                            progress: Progress, cancel: threading.Event) -> Transcript:
    from pocketsphinx import Decoder

    dec = Decoder(samprate=16000, loglevel="FATAL")
    pcm = (np.clip(audio16k, -1, 1) * 32767).astype(np.int16)
    words: list[Word] = []
    # Decode each voiced region as its own utterance (chunked to <= 25 s) for speed and stable timing.
    chunks: list[tuple[float, float]] = []
    for a, b in regions:
        a = max(0.0, a - 0.15)
        b = b + 0.15
        while b - a > 25:
            chunks.append((a, a + 25))
            a += 25
        chunks.append((a, b))
    total = sum(b - a for a, b in chunks) or 1.0
    done = 0.0
    for a, b in chunks:
        if cancel.is_set():
            raise Cancelled()
        sa, sb = int(a * 16000), min(len(pcm), int(b * 16000))
        if sb - sa < 1600:
            continue
        dec.start_utt()
        dec.process_raw(pcm[sa:sb].tobytes(), full_utt=True)
        dec.end_utt()
        for s in dec.seg():
            w = s.word
            if w.startswith("<") or w.startswith("[") or w in ("<sil>", "++NOISE++"):
                continue
            w = w.split("(")[0]
            st = a + s.start_frame / 100.0
            en = a + (s.end_frame + 1) / 100.0
            prob = float(np.clip(np.exp(s.prob / 10000.0) if s.prob else 0.6, 0.05, 1.0))
            words.append(Word(w, st, en, prob))
        done += b - a
        progress(min(1.0, done / total))
    return Transcript(words, "en", "pocketsphinx", "en-us (bundled)", False,
                      ["Transcribed with the offline fallback engine. Install faster-whisper for much better accuracy."])


def choose_engine() -> str:
    e = settings.engine
    if e == "faster-whisper":
        if not whisper_available():
            raise TranscriptionError("faster-whisper is not installed on the server.")
        return e
    if e == "pocketsphinx":
        if not pocketsphinx_available():
            raise TranscriptionError("pocketsphinx is not installed on the server.")
        return e
    if whisper_available():
        return "faster-whisper"
    if pocketsphinx_available():
        return "pocketsphinx"
    raise TranscriptionError("No speech recognition engine is installed. Run: pip install faster-whisper")


def finalize(t: Transcript) -> Transcript:
    """Sort, de-overlap and index words."""
    ws = sorted((w for w in t.words if w.end > w.start), key=lambda w: w.start)
    for k in range(1, len(ws)):
        if ws[k].start < ws[k - 1].end:
            mid = (ws[k].start + ws[k - 1].end) / 2
            ws[k - 1].end = max(ws[k - 1].start + 0.01, mid)
            ws[k].start = ws[k - 1].end
    for k, w in enumerate(ws):
        w.index = k
    t.words = ws
    return t
