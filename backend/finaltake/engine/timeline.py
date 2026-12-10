"""Pacing + edit decision list (EDL).

`build_timeline` turns (analysis, settings, user decisions) into the list of
retained source segments, the mapping from original to edited time, and the
statistics shown in the editor. The browser preview and the final render both
use this one function, so what you hear is what you export.

Everything is non-destructive: the original recording is never modified, and
every decision can be reversed by changing `state`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..vad import VadProfile, classify_gap, profile, quietest_point
from .script import coverage as script_coverage
from .text import ends_clause, is_terminal

PRESETS: dict[str, dict[str, Any]] = {
    "natural": {
        "pause_word": 0.26, "pause_sentence": 0.5, "pause_paragraph": 0.85, "dramatic_max": 1.3,
        "min_silence": 0.55, "retake_sensitivity": "low", "remove_fillers": True, "remove_stutters": True,
        "keep_breaths": True, "crossfade_ms": 15, "silence_threshold_db": None, "paragraph_gap": 1.4,
    },
    "youtube": {
        "pause_word": 0.18, "pause_sentence": 0.36, "pause_paragraph": 0.62, "dramatic_max": 0.85,
        "min_silence": 0.35, "retake_sensitivity": "medium", "remove_fillers": True, "remove_stutters": True,
        "keep_breaths": True, "crossfade_ms": 12, "silence_threshold_db": None, "paragraph_gap": 1.4,
    },
    "fast": {
        "pause_word": 0.11, "pause_sentence": 0.24, "pause_paragraph": 0.42, "dramatic_max": 0.5,
        "min_silence": 0.22, "retake_sensitivity": "high", "remove_fillers": True, "remove_stutters": True,
        "keep_breaths": False, "crossfade_ms": 8, "silence_threshold_db": None, "paragraph_gap": 1.4,
    },
}
PRESETS["custom"] = dict(PRESETS["youtube"])
SENSITIVITY = {"low": 0.8, "medium": 0.72, "high": 0.62}
REVIEW_FLOOR = 0.45
LEAD_IN = 0.25
TAIL_OUT = 0.45
GUARD = 0.012  # never cut within 12 ms of a removed word's edge

CATEGORIES = ["repeated_takes", "false_starts", "stutters", "filler_words", "commentary", "dead_spaces"]


def resolve_settings(preset: str = "youtube", overrides: dict | None = None) -> dict:
    base = dict(PRESETS.get(preset, PRESETS["youtube"]))
    for k, v in (overrides or {}).items():
        if k in base:
            base[k] = v
    base["preset"] = preset if preset in PRESETS else "youtube"
    # clamp to sane ranges
    for k, lo, hi in [("pause_word", 0.03, 2), ("pause_sentence", 0.05, 3), ("pause_paragraph", 0.05, 5),
                      ("dramatic_max", 0.05, 5), ("min_silence", 0.08, 5), ("crossfade_ms", 0, 60)]:
        base[k] = float(min(hi, max(lo, float(base[k]))))
    if base["retake_sensitivity"] not in SENSITIVITY:
        base["retake_sensitivity"] = "medium"
    return base


@dataclass
class W:
    text: str
    start: float
    end: float
    index: int


def edit_auto(edit: dict, s: dict) -> bool:
    c = edit["confidence"]
    k = edit["kind"]
    if k == "filler":
        return s["remove_fillers"] and c >= 0.65
    if k == "stutter":
        return s["remove_stutters"] and c >= 0.8
    return c >= SENSITIVITY[s["retake_sensitivity"]]


def edit_enabled(edit: dict, s: dict) -> bool:
    if edit["kind"] == "filler":
        return bool(s["remove_fillers"])
    if edit["kind"] == "stutter":
        return bool(s["remove_stutters"])
    return True


def build_timeline(analysis: dict, settings: dict, state: dict | None, env_db: np.ndarray | None) -> dict:
    state = state or {}
    s = settings
    words = [W(w["text"], w["start"], w["end"], w["i"]) for w in analysis["transcript"]["words"]]
    n = len(words)
    dur = float(analysis["duration"])
    punctuated = analysis["transcript"].get("punctuated", True)
    edits = analysis["edits"]
    bypass = bool(state.get("bypass"))
    edit_over = state.get("edits") or {}
    take_over = state.get("takes") or {}
    word_over = {int(k): v for k, v in (state.get("words") or {}).items()}
    gap_over = state.get("gaps") or {}

    if env_db is None:
        env_db = np.full(max(1, int(dur * 100) + 1), -60.0, dtype=np.float32)
    prof: VadProfile = profile(env_db, s.get("silence_threshold_db"))

    # ---- decide which words are removed, and why
    removed = [False] * n
    source: list[str | None] = [None] * n
    edit_status: dict[str, dict] = {}
    for e in edits:
        enabled = edit_enabled(e, s)
        auto = enabled and edit_auto(e, s)
        review = enabled and not auto and e["confidence"] >= REVIEW_FLOOR
        if e["kind"] == "retake":
            choice = take_over.get(e["id"])
            if choice is None:
                choice = e["default_take"] if auto else -1
            choice = int(choice)
            applied = choice >= 0
            edit_status[e["id"]] = {"applied": applied, "take": choice, "auto": auto, "review": review,
                                    "user": e["id"] in take_over}
            if applied and not bypass:
                win = e["attempts"][min(choice, len(e["attempts"]) - 1)]
                for k in range(e["range"][0], e["range"][1]):
                    if not (win["start"] <= k < win["end"]):
                        removed[k] = True
                        source[k] = source[k] or e["id"]
        else:
            ov = edit_over.get(e["id"])
            applied = bool(ov["applied"]) if isinstance(ov, dict) and "applied" in ov else auto
            edit_status[e["id"]] = {"applied": applied, "auto": auto, "review": review, "user": e["id"] in edit_over}
            if applied and not bypass:
                for k in range(e["span"][0], e["span"][1]):
                    removed[k] = True
                    source[k] = source[k] or e["id"]
    if not bypass:
        for k, v in word_over.items():
            if 0 <= k < n:
                if v == "remove":
                    removed[k], source[k] = True, "manual"
                elif v == "keep":
                    removed[k], source[k] = False, None

    kept_idx = [k for k in range(n) if not removed[k]]
    para_of_word = _script_paragraphs(analysis, n)

    def snap(lo: float, hi: float, target: float) -> float:
        if hi <= lo:
            return (lo + hi) / 2
        t = quietest_point(env_db, max(lo, target - 0.06), min(hi, target + 0.06), target)
        return float(min(hi, max(lo, t)))

    segs: list[list[float]] = []
    pauses: list[dict] = []

    if bypass or not words:
        segs = [[0.0, dur]]
    elif kept_idx:
        first = words[kept_idx[0]]
        lo_bound = words[first.index - 1].end + GUARD if first.index > 0 else 0.0
        lead = first.start - lo_bound
        if first.index == 0 and lead <= LEAD_IN + 0.05:
            cur = 0.0
        else:
            cur = snap(max(lo_bound, first.start - LEAD_IN - 0.05), first.start - min(0.02, lead),
                       first.start - min(LEAD_IN, lead))
            if lead > LEAD_IN + 0.3:
                pauses.append(_pause("lead", lo_bound, first.start, first.start - cur, None))
        for a_i, b_i in zip(kept_idx, kept_idx[1:]):
            a, b = words[a_i], words[b_i]
            adjacent = b_i == a_i + 1
            ga = (words[a_i + 1].start if not adjacent else b.start) - a.end
            gb = b.start - (words[b_i - 1].end if not adjacent else a.end)
            ptype = _pause_type(a, b, ga, punctuated, s, para_of_word, words, kept_idx, b_i)
            target = {"word": s["pause_word"], "clause": (s["pause_word"] + s["pause_sentence"]) / 2,
                      "sentence": s["pause_sentence"], "paragraph": s["pause_paragraph"],
                      "dramatic": s["dramatic_max"]}[ptype]
            gid = f"g{a_i}"
            if adjacent:
                g = b.start - a.end
                if gap_over.get(gid) == "keep" and g >= s["min_silence"]:
                    pauses.append(_pause(ptype, a.end, b.start, g, gid, restored=True))
                    continue
                if g < max(s["min_silence"], target + 0.04):
                    continue
                h = target * 0.45
                t = target - h
                if s["keep_breaths"]:
                    br = classify_gap(env_db, prof, a.end, b.start)["breath_start"]
                    if br is not None and b.start - br <= 0.7 and br > a.end + h + 0.05:
                        t = max(t, b.start - br + 0.03)
                c1 = snap(a.end + min(0.03, g / 4), b.start - t - 0.01, a.end + h)
                c2 = snap(c1 + 0.01, b.start - min(0.02, g / 4), b.start - t)
                segs.append([cur, c1])
                cur = c2
                pauses.append(_pause(ptype, a.end, b.start, (c1 - a.end) + (b.start - c2), gid))
            else:
                # Split the target pause across the natural gaps on each side of the cut;
                # if one side is short, borrow from the other.
                h = min(max(0.0, ga - GUARD), target * 0.5)
                t = min(max(0.0, gb - GUARD), target - h)
                if t < target * 0.5:
                    h = min(max(0.0, ga - GUARD), target - t)
                if s["keep_breaths"] and gb > 0.15:
                    br = classify_gap(env_db, prof, words[b_i - 1].end, b.start)["breath_start"]
                    if br is not None and b.start - br <= 0.7:
                        t = min(max(0.0, gb - GUARD), max(t, b.start - br + 0.03))
                next_removed_start = words[a_i + 1].start
                prev_removed_end = words[b_i - 1].end
                c1 = snap(a.end + min(0.015, ga / 2), max(a.end, next_removed_start - GUARD), a.end + h)
                c2 = snap(min(b.start, prev_removed_end + GUARD), b.start - min(0.015, gb / 2), b.start - t)
                segs.append([cur, c1])
                cur = c2
        last = words[kept_idx[-1]]
        hi_bound = words[last.index + 1].start - GUARD if last.index + 1 < n else dur
        end = min(hi_bound, last.end + TAIL_OUT)
        if last.index + 1 >= n and dur - last.end <= TAIL_OUT + 0.1:
            end = dur
        elif dur - last.end > TAIL_OUT + 0.3 and last.index + 1 >= n:
            pauses.append(_pause("tail", last.end, dur, end - last.end, None))
        segs.append([cur, max(cur, end)])

    # ---- merge, then map to edited time with crossfades
    merged: list[list[float]] = []
    for a, b in segs:
        if b - a < 0.005:
            continue
        if merged and a - merged[-1][1] < 0.002:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    xf = s["crossfade_ms"] / 1000.0
    out_segments = []
    t = 0.0
    for i, (a, b) in enumerate(merged):
        x = 0.0
        if i > 0 and not bypass:
            x = min(xf, (b - a) / 2, (merged[i - 1][1] - merged[i - 1][0]) / 2)
        start_out = max(0.0, t - x)
        out_segments.append({"src_start": round(a, 4), "src_end": round(b, 4), "out_start": round(start_out, 4),
                             "out_end": round(start_out + (b - a), 4), "xfade_in": round(x, 4)})
        t = start_out + (b - a)
    edited_duration = t

    # ---- words with edited times
    out_words = []
    si = 0
    for k in range(n):
        w = words[k]
        entry = {"i": k, "removed": removed[k], "source": source[k]}
        if not removed[k]:
            while si < len(out_segments) - 1 and out_segments[si]["src_end"] < w.start + 0.001:
                si += 1
            sg = out_segments[si] if out_segments else None
            if sg and sg["src_start"] - 0.02 <= w.start <= sg["src_end"]:
                entry["out_start"] = round(sg["out_start"] + max(0.0, w.start - sg["src_start"]), 3)
                entry["out_end"] = round(sg["out_start"] + min(sg["src_end"], w.end) - sg["src_start"], 3)
        out_words.append(entry)

    # ---- removed regions (for the waveform) and per-category stats
    edit_by_id = {e["id"]: e for e in edits}
    cuts = []
    prev = 0.0
    bounds = [(sg["src_start"], sg["src_end"]) for sg in out_segments] + [(dur, dur)]
    for a, b in bounds:
        if a - prev > 0.01:
            cats, ids = set(), set()
            for k in range(n):
                w = words[k]
                if w.end > prev and w.start < a and removed[k]:
                    src = source[k]
                    ids.add(src)
                    cats.add("manual" if src == "manual" else edit_by_id[src]["category"] if src in edit_by_id else "manual")
            cuts.append({"start": round(prev, 3), "end": round(a, 3),
                         "categories": sorted(cats) or ["dead_spaces"], "edit_ids": sorted(x for x in ids if x)})
        prev = max(prev, b)
    stats = {c: {"count": 0, "seconds": 0.0} for c in CATEGORIES + ["manual"]}
    for c in cuts:
        cat = c["categories"][0] if c["categories"] else "dead_spaces"
        stats.setdefault(cat, {"count": 0, "seconds": 0.0})["seconds"] += c["end"] - c["start"]
    for e in edits:
        st = edit_status[e["id"]]
        if st["applied"]:
            stats[e["category"]]["count"] += 1
    stats["dead_spaces"]["count"] = sum(1 for p in pauses if not p.get("restored"))
    for v in stats.values():
        v["seconds"] = round(v["seconds"], 2)
    review_count = sum(1 for e in edits if edit_status[e["id"]]["review"] and not edit_status[e["id"]]["user"]
                       and not edit_status[e["id"]]["applied"])

    result = {
        "settings": s,
        "original_duration": round(dur, 3),
        "edited_duration": round(edited_duration, 3),
        "segments": out_segments,
        "words": out_words,
        "edit_status": edit_status,
        "pauses": pauses,
        "cuts": cuts,
        "stats": stats,
        "review_count": review_count,
        "vad": prof.to_dict(),
    }
    if analysis.get("script"):
        result["script_coverage"] = script_coverage(analysis["script"]["sentences"], analysis["script"]["unit_map"],
                                                    words, [not r for r in removed])
    return result


def _pause(ptype: str, a: float, b: float, kept: float, gid: str | None, restored: bool = False) -> dict:
    return {"id": gid, "type": ptype, "start": round(a, 3), "end": round(b, 3), "original": round(b - a, 3),
            "kept": round(max(0.0, kept), 3), "restored": restored}


def _pause_type(a: W, b: W, gap: float, punctuated: bool, s: dict, para_of_word, words, kept_idx, b_i) -> str:
    sentence_end = is_terminal(a.text) or (not punctuated and gap >= 0.7) or a.text.rstrip().endswith(("...", "…"))
    if sentence_end:
        if gap >= s["paragraph_gap"] or (para_of_word and para_of_word[a.index] is not None
                                         and para_of_word[b.index] is not None
                                         and para_of_word[a.index] != para_of_word[b.index]):
            return "paragraph"
        # Dramatic pause: a question or trailing ellipsis, or a very short punchy sentence follows.
        if gap >= s["pause_sentence"] + 0.25:
            if a.text.rstrip().endswith(("?", "...", "…", ":")):
                return "dramatic"
            j = b_i
            cnt = 0
            while j < len(words) and cnt < 6:
                cnt += 1
                if is_terminal(words[j].text):
                    break
                j += 1
            if cnt <= 3 and j < len(words) and is_terminal(words[j].text):
                return "dramatic"
        return "sentence"
    if ends_clause(a.text):
        return "clause"
    return "word"


def _script_paragraphs(analysis: dict, n: int) -> list | None:
    sc = analysis.get("script")
    if not sc:
        return None
    para = [None] * n
    sents = sc["sentences"]
    for u in sc["unit_map"]:
        if u.get("script") is not None and u.get("score", 0) >= 70:
            p = sents[u["script"]]["paragraph"]
            for k in range(u["start"], min(n, u["end"])):
                para[k] = p
    return para
