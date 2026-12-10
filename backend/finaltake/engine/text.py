"""Token normalisation and sentence-unit segmentation."""
from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

_STRIP = re.compile(r"[^\w']+", re.UNICODE)
_TERMINAL = re.compile(r"[.!?]['\"”’)]*$")
_TRUNC = re.compile(r"(-|—|–|\.\.\.|…)['\"]*$")

_NUM_WORDS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
    "6": "six", "7": "seven", "8": "eight", "9": "nine", "10": "ten",
}

FILLERS = {"um", "umm", "ummm", "uh", "uhh", "uhm", "er", "erm", "ah", "ahh", "hmm", "hm", "mm", "mmm", "eh"}
SOFT_FILLERS = {"ah", "eh"}  # sometimes expressive, so lower confidence


def norm(token: str) -> str:
    t = unicodedata.normalize("NFKC", token).lower().replace("’", "'")
    t = _STRIP.sub("", t).strip("'")
    return _NUM_WORDS.get(t, t)


def is_terminal(text: str) -> bool:
    return bool(_TERMINAL.search(text.strip())) and not text.strip().endswith("...") and not text.strip().endswith("…")


def is_truncated(text: str) -> bool:
    """Word ends with a dash or ellipsis: the speaker trailed off or cut themselves off."""
    return bool(_TRUNC.search(text.strip()))


def ends_clause(text: str) -> bool:
    return text.strip().endswith((",", ";", ":"))


def tok_eq(a: str, b: str) -> bool:
    """Fuzzy token equality that tolerates small transcription differences."""
    if a == b:
        return True
    if not a or not b:
        return False
    if len(a) >= 5 and len(b) >= 5:
        return fuzz.ratio(a, b) >= 85
    return False


def is_prefix_fragment(a: str, b: str) -> bool:
    """`a` is a cut-off beginning of `b` ("transis" -> "transistor")."""
    return 1 <= len(a) < len(b) and b.startswith(a) and (len(a) >= 2 or len(b) <= 4 or True)


def unit_starts(words, punctuated: bool, gap_s: float | None = None) -> list[bool]:
    """Mark words that begin a new spoken unit (sentence, or phrase after a cut-off / long pause)."""
    if gap_s is None:
        gap_s = 0.7 if punctuated else 0.45
    out = [False] * len(words)
    for k, w in enumerate(words):
        if k == 0:
            out[k] = True
            continue
        prev = words[k - 1]
        if is_terminal(prev.text) or is_truncated(prev.text):
            out[k] = True
        elif w.start - prev.end >= gap_s:
            out[k] = True
    return out


def unit_end_index(starts: list[bool], k: int) -> int:
    """Exclusive end of the unit that contains word k."""
    n = len(starts)
    j = k + 1
    while j < n and not starts[j]:
        j += 1
    return j


def join_words(words) -> str:
    return " ".join(w.text for w in words)
