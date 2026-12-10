"""Adaptive voice-activity analysis on a 10 ms energy envelope.

The thresholds adapt to the recording: the noise floor is estimated from the
quietest frames and the speech level from the loudest, so quiet speakers and
noisy rooms both work without manual tuning.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .audio import FRAME_S


@dataclass
class VadProfile:
    noise_floor_db: float
    speech_level_db: float
    threshold_db: float
    snr_db: float

    def to_dict(self) -> dict:
        return {k: round(float(v), 1) for k, v in self.__dict__.items()}


def profile(env_db: np.ndarray, threshold_offset_db: float | None = None) -> VadProfile:
    if len(env_db) == 0:
        return VadProfile(-90, -90, -60, 0)
    floor = float(np.percentile(env_db, 10))
    speech = float(np.percentile(env_db, 95))
    snr = max(0.0, speech - floor)
    if threshold_offset_db is None:
        # Sit about 30% of the way from noise floor to speech, but at least 6 dB above the floor.
        thr = floor + max(6.0, 0.3 * snr)
    else:
        thr = floor + threshold_offset_db
    return VadProfile(floor, speech, thr, snr)


def speech_mask(env_db: np.ndarray, prof: VadProfile, hangover_frames: int = 8) -> np.ndarray:
    """Boolean speech mask with hangover so word tails are not chopped."""
    m = env_db > prof.threshold_db
    if not m.any():
        return m
    # Dilate by hangover to protect consonant tails / onsets.
    idx = np.flatnonzero(m)
    out = np.zeros_like(m)
    for i in idx:
        out[max(0, i - hangover_frames // 2): i + hangover_frames + 1] = True
    return out


def speech_regions(env_db: np.ndarray, prof: VadProfile, min_gap_s: float = 0.15) -> list[tuple[float, float]]:
    m = speech_mask(env_db, prof)
    regions: list[tuple[float, float]] = []
    start = None
    for i, v in enumerate(m):
        if v and start is None:
            start = i
        elif not v and start is not None:
            regions.append((start * FRAME_S, i * FRAME_S))
            start = None
    if start is not None:
        regions.append((start * FRAME_S, len(m) * FRAME_S))
    merged: list[tuple[float, float]] = []
    for r in regions:
        if merged and r[0] - merged[-1][1] < min_gap_s:
            merged[-1] = (merged[-1][0], r[1])
        else:
            merged.append(r)
    return merged


def quietest_point(env_db: np.ndarray, lo: float, hi: float, target: float) -> float:
    """Return the time of the quietest 10 ms frame in [lo, hi], preferring frames near `target`.

    Used to place cut points where they are least audible.
    """
    if hi - lo < 2 * FRAME_S:
        return max(lo, min(hi, target))
    a = max(0, int(lo / FRAME_S))
    b = min(len(env_db), int(hi / FRAME_S))
    if b <= a:
        return max(lo, min(hi, target))
    seg = env_db[a:b]
    # Penalise distance from target slightly (1 dB per 50 ms) so we do not drift far.
    t = (np.arange(a, b) + 0.5) * FRAME_S
    score = seg + np.abs(t - target) * 20.0
    return float(t[int(np.argmin(score))])


def refine_word_edges(words: list, env_db: np.ndarray, prof: VadProfile, max_shift: float = 0.08) -> None:
    """Nudge recogniser word boundaries outwards to the true speech edges.

    ASR timestamps often clip the first or last consonant. We extend a word's
    start backwards / end forwards while the energy stays above the speech
    threshold, bounded by `max_shift` and by neighbouring words.
    """
    n = len(env_db)
    for k, w in enumerate(words):
        prev_end = words[k - 1].end if k > 0 else 0.0
        next_start = words[k + 1].start if k + 1 < len(words) else n * FRAME_S
        i = int(w.start / FRAME_S)
        lim = max(int((w.start - max_shift) / FRAME_S), int(prev_end / FRAME_S), 0)
        while i - 1 >= lim and env_db[i - 1] > prof.threshold_db:
            i -= 1
        w.start = min(w.start, i * FRAME_S)
        j = int(np.ceil(w.end / FRAME_S))
        lim2 = min(int((w.end + max_shift) / FRAME_S), int(next_start / FRAME_S), n)
        while j < lim2 and env_db[j] > prof.threshold_db:
            j += 1
        w.end = max(w.end, j * FRAME_S)


def classify_gap(env_db: np.ndarray, prof: VadProfile, lo: float, hi: float) -> dict:
    """Describe what is inside a gap between two words.

    Returns the fraction of frames above the speech threshold (untranscribed
    sound such as breaths, fillers the recogniser dropped, or noise) and
    whether there is a breath-like event right before `hi`.
    """
    a, b = int(lo / FRAME_S), int(hi / FRAME_S)
    seg = env_db[a:b]
    if len(seg) == 0:
        return {"active": 0.0, "breath_start": None}
    active = float(np.mean(seg > prof.threshold_db))
    # Breath: moderately loud (between floor+4 dB and threshold+6 dB) region ending within 120 ms of the next word.
    breath_start = None
    lo_db = prof.noise_floor_db + 4
    hi_db = prof.threshold_db + 6
    k = len(seg) - 1
    tail_skip = 0
    while k >= 0 and tail_skip < 12 and not (lo_db < seg[k] < hi_db):
        k -= 1
        tail_skip += 1
    end_k = k
    while k >= 0 and lo_db < seg[k] < hi_db:
        k -= 1
    length = (end_k - k) * FRAME_S
    if 0.12 <= length <= 0.7:
        breath_start = lo + (k + 1) * FRAME_S
    return {"active": round(active, 3), "breath_start": breath_start}
