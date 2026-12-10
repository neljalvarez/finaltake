"""Helpers for text-level detection tests (no audio needed)."""
from __future__ import annotations

from finaltake.engine.detect import detect
from finaltake.engine.timeline import SENSITIVITY
from finaltake.transcribe import Word


def make_words(text: str, gap: float = 0.1, pause: float = 0.6, prob: float = 0.92) -> list[Word]:
    ws, t = [], 0.3
    for tok in text.split():
        if tok.startswith("<") and tok.endswith(">"):
            t += float(tok[1:-1])
            continue
        d = 0.07 * len(tok) + 0.1
        ws.append(Word(tok, t, t + d, prob, len(ws)))
        t += d + (pause if tok.endswith((".", "...", "—", "?", "!", "-")) else gap)
    return ws


def auto_removed(words, sensitivity: str = "medium", punctuated: bool = True, unit_map=None):
    """Apply detection the way the editor does by default; return (result_text, analysis)."""
    r = detect(words, punctuated, unit_map)
    thr = SENSITIVITY[sensitivity]
    removed = set()
    for e in r["edits"]:
        if e["kind"] == "filler":
            ok = e["confidence"] >= 0.65
        elif e["kind"] == "stutter":
            ok = e["confidence"] >= 0.8
        else:
            ok = e["confidence"] >= thr
        if not ok:
            continue
        if e["kind"] == "retake":
            w = e["attempts"][e["default_take"]]
            removed.update(k for k in range(*e["range"]) if not (w["start"] <= k < w["end"]))
        else:
            removed.update(range(*e["span"]))
    return " ".join(w.text for w in words if w.index not in removed), r


def clean(s: str) -> str:
    return " ".join(s.split())
