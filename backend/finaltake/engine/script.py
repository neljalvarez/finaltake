"""Optional script-guided editing: parse a reference script, align spoken units to it,
flag off-script speech, and report which script lines were (not) recorded."""
from __future__ import annotations

import difflib
import re

from rapidfuzz import fuzz

from .text import norm, unit_end_index

_SRT_TIME = re.compile(r"^\s*\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}\s*-->")
_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"'”’)]*\s+")


def parse_script(raw: str, filename: str = "") -> list[dict]:
    """Return script sentences: [{"i", "text", "paragraph"}]."""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    is_srt = filename.lower().endswith((".srt", ".vtt")) or bool(re.search(r"\d+:\d{2}:\d{2}[,.]\d+\s*-->", raw))
    lines = []
    if is_srt:
        blocks = re.split(r"\n\s*\n", raw)
        for b in blocks:
            text = [ln for ln in b.split("\n") if ln.strip() and not ln.strip().isdigit()
                    and not _SRT_TIME.match(ln) and ln.strip() != "WEBVTT"]
            if text:
                lines.append(" ".join(text))
        paragraphs = [" ".join(lines)]
    else:
        txt = re.sub(r"^\s{0,3}(#{1,6}|>|[-*+]\s|\d+\.\s)", "", raw, flags=re.M)
        txt = re.sub(r"[*_`]{1,3}", "", txt)
        paragraphs = [p.replace("\n", " ").strip() for p in re.split(r"\n\s*\n", txt) if p.strip()]
    out = []
    for pi, para in enumerate(paragraphs):
        para = re.sub(r"<[^>]+>", "", para)
        para = re.sub(r"\[[^\]]*\]", "", para)  # stage directions like [pause]
        for s in _SENT_SPLIT.split(para):
            s = s.strip()
            if s and any(c.isalnum() for c in s):
                out.append({"i": len(out), "text": s, "paragraph": pi})
    return out


def _ntext(s: str) -> str:
    return " ".join(t for t in (norm(x) for x in s.split()) if t)


def align_units(words, unit_starts_idx: list[int], sentences: list[dict]) -> list[dict]:
    """Map each transcript unit to its best-matching script sentence."""
    if not sentences:
        return []
    n = len(words)
    starts = [False] * n
    for k in unit_starts_idx:
        starts[k] = True
    snorm = [_ntext(s["text"]) for s in sentences]
    units = []
    k = 0
    expected = 0
    while k < n:
        e = unit_end_index(starts, k)
        text = _ntext(" ".join(w.text for w in words[k:e]))
        best, best_score = None, 0.0
        if text:
            for si, st in enumerate(snorm):
                if not st:
                    continue
                r = fuzz.ratio(text, st)
                # An unfinished attempt matches the beginning of a script line.
                if len(text) < len(st):
                    r = max(r, fuzz.ratio(text, st[: len(text)]) * 0.9)
                if expected - 1 <= si <= expected + 3:
                    r += 4
                if r > best_score:
                    best, best_score = si, r
        units.append({"start": k, "end": e, "script": best if best_score >= 50 else None,
                      "score": round(min(100.0, best_score), 1), "text": text})
        if best is not None and best_score >= 70:
            expected = best + 1
        k = e
    return units


def off_script_edits(unit_map: list[dict], words, existing: list[dict]) -> list[dict]:
    """Short units that match nothing in the script are likely recording commentary."""
    covered = set()
    for e in existing:
        r = e.get("range") or e.get("span")
        if r:
            covered.update(range(r[0], r[1]))
    edits = []
    for u in unit_map:
        if u["script"] is None and u["score"] < 45 and (u["end"] - u["start"]) <= 14:
            if any(k in covered for k in range(u["start"], u["end"])):
                continue
            txt = " ".join(w.text for w in words[u["start"]:u["end"]])
            edits.append({"id": f"o{len(edits) + 1}", "kind": "off_script", "category": "commentary",
                          "confidence": 0.55, "reason": f'Not in your script: "{txt[:80]}"',
                          "signals": ["no matching script line"], "span": [u["start"], u["end"]]})
    return edits


def coverage(sentences: list[dict], unit_map: list[dict], words, kept: list[bool]) -> dict:
    """Which script lines are present in the current edit, and how closely."""
    by_sentence: dict[int, list[int]] = {}
    for u in unit_map:
        if u["script"] is not None and u["score"] >= 60:
            ks = [k for k in range(u["start"], u["end"]) if kept[k]]
            if ks:
                by_sentence.setdefault(u["script"], []).extend(ks)
    lines = []
    counts = {"recorded": 0, "partial": 0, "missing": 0}
    last_time = -1.0
    for s in sentences:
        ks = sorted(set(by_sentence.get(s["i"], [])))
        spoken = " ".join(words[k].text for k in ks)
        target = _ntext(s["text"])
        got = _ntext(spoken)
        score = fuzz.ratio(target, got) if got else 0.0
        if score >= 85:
            status = "recorded"
        elif score >= 55:
            status = "partial"
        else:
            status = "missing"
        counts[status] += 1
        diff_missing, diff_extra = [], []
        if got and status != "recorded":
            sm = difflib.SequenceMatcher(a=target.split(), b=got.split())
            for op, a1, a2, b1, b2 in sm.get_opcodes():
                if op in ("replace", "delete"):
                    diff_missing.extend(target.split()[a1:a2])
                if op in ("replace", "insert"):
                    diff_extra.extend(got.split()[b1:b2])
        t = words[ks[0]].start if ks else None
        out_of_order = t is not None and t < last_time
        if t is not None:
            last_time = max(last_time, t)
        lines.append({"i": s["i"], "text": s["text"], "paragraph": s["paragraph"], "status": status,
                      "score": round(score), "spoken": spoken, "start": t,
                      "missing_words": diff_missing[:12], "different_words": diff_extra[:12],
                      "out_of_order": out_of_order})
    total = max(1, len(sentences))
    return {"lines": lines, "counts": counts,
            "coverage_pct": round(100 * (counts["recorded"] + 0.5 * counts["partial"]) / total)}
