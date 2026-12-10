"""Mistake detection: repeated takes, false starts, stutters, fillers, commentary.

Design principles
-----------------
* Retakes are found by *local restart* analysis, never by comparing every
  sentence with every other sentence. A restart is a point where the speaker
  begins saying again what they just said: the earlier attempt must be an
  (approximate) prefix of the later one, anchored on the opening words, and
  within a short window of time.
* Default: keep the LAST complete attempt. If the last attempt is itself cut
  off and shorter than an earlier complete one, the earlier one wins.
* Every proposal carries a confidence and a plain-English reason. Only
  high-confidence proposals are applied automatically; the rest are marked
  for review. Removing good narration is worse than leaving a mistake, so the
  scoring is deliberately conservative.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .text import (FILLERS, SOFT_FILLERS, is_prefix_fragment, is_terminal, is_truncated, norm, tok_eq,
                   unit_end_index, unit_starts)

MAX_WINDOW_WORDS = 140
MAX_WINDOW_S = 75.0

# Words people repeat on purpose ("really, really fast", "no, no, no").
INTENSIFIERS = {
    "really", "very", "so", "no", "yes", "yeah", "bye", "ha", "haha", "go", "more", "again", "much", "too",
    "far", "well", "long", "many", "please", "hey", "oh", "wow", "now", "round", "over", "on", "and", "tick",
    "knock", "step", "by", "boom", "bang", "buzz", "beep", "la", "na", "blah", "chop", "check", "nope", "yep",
    "okay", "ok", "faster", "higher", "louder", "bigger", "deeper", "further", "slowly", "little", "bit",
}
GRAMMATICAL_DOUBLES = {"had", "that", "is", "do", "the"}  # "had had", "that that" can be correct English
GRAMMATICAL_DOUBLES -= {"the"}
RHETORICAL_LINKS = {"and", "or", "by", "after", "to", "upon", "for", "over", "than", "then"}
STOPWORDS = {
    "a", "an", "the", "this", "that", "these", "those", "it", "its", "is", "are", "was", "were", "be", "been",
    "of", "to", "in", "on", "at", "for", "with", "and", "or", "but", "so", "as", "by", "from", "your", "my",
    "our", "their", "his", "her", "you", "we", "they", "i", "he", "she", "me", "us", "them", "do", "does",
    "did", "have", "has", "had", "will", "would", "can", "could", "just", "very", "really", "then", "there",
    "here", "now", "also", "too", "all", "some", "any", "what", "which", "who", "how", "when", "where", "if",
    "not", "no", "up", "out", "about", "into", "like", "well", "okay", "ok", "right", "one", "per", "every",
    "each", "than", "more", "most", "much", "many", "only", "even", "still", "yet", "should", "may", "might",
}

STRONG_CUE_PATTERNS = [
    r"let me (?:try|say|do|read|start|record|take) (?:that|this|it)(?: (?:line|sentence|part|bit|one|whole thing))? (?:again|over)",
    r"let me (?:restart|redo|rephrase|start over|try again|say it again|do it again|take that again)(?: (?:that|this|it))?",
    r"(?:i'll|ill|i will|lemme|gonna|going to) (?:try|say|do|redo|read) (?:that|this|it) again",
    r"take (?:two|three|four|five|six|seven|2|3|4|5|6|7)",
    r"scratch that|strike that|start over|from the top|one more time|let's try that again|lets try that again",
    r"no (?:that's|that is|thats) (?:wrong|not right|not it)",
    r"(?:i|i've|ive) (?:messed|screwed) (?:that|it) up|i messed up",
    r"(?:okay|ok|alright|all right) again",
    r"again from (?:the top|the start|the beginning)",
    r"(?:i'll|ill|we'll|i will|we will) (?:cut|edit) (?:that|this) (?:out|later)",
    r"(?:cut|edit) (?:that|this) out",
    r"is this (?:thing )?(?:on|recording|working)",
    r"(?:testing|test) one two(?: three)?",
    r"where was i",
    r"(?:recording|rolling) now",
    r"(?:that|this) (?:didn't|did not) come out right",
    r"(?:say|try) (?:that|it) again",
]
_STRONG_RE = re.compile(r"(?<![\w'])(?:" + "|".join(STRONG_CUE_PATTERNS) + r")(?![\w'])")
WEAK_CUE_WORDS = {
    "wait", "sorry", "oops", "ugh", "actually", "no", "okay", "ok", "hmm", "again", "alright", "right", "so",
    "hold", "on", "hang", "dang", "darn", "shoot", "oh", "um", "uh", "umm", "uhh", "erm", "er", "let", "me",
    "think", "hmm", "mm", "nope", "argh", "whoops", "god", "geez", "man", "all", "yeah",
}
WEAK_TRIGGERS = {"wait", "sorry", "oops", "ugh", "actually", "shoot", "dang", "darn", "whoops", "argh", "hold", "hang"}


@dataclass
class Edit:
    id: str
    kind: str  # retake | stutter | filler | commentary | off_script
    category: str  # repeated_takes | false_starts | stutters | filler_words | commentary
    confidence: float
    reason: str
    span: tuple[int, int] | None = None  # word index range [start, end)
    attempts: list[dict] = field(default_factory=list)
    default_take: int = -1
    range: tuple[int, int] | None = None  # retake group word range [start, end)
    signals: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {
            "id": self.id, "kind": self.kind, "category": self.category,
            "confidence": round(self.confidence, 2), "reason": self.reason, "signals": self.signals,
        }
        if self.span is not None:
            d["span"] = list(self.span)
        if self.kind == "retake":
            d["attempts"] = self.attempts
            d["default_take"] = self.default_take
            d["range"] = list(self.range)
        return d


# --------------------------------------------------------------------------- alignment


@dataclass
class Align:
    matched: int
    cost: int
    last_a: int  # index of last matched token of A (-1 if none)
    b_end: int  # number of B tokens consumed
    trunc: bool  # last A token matched as a cut-off fragment
    mask: int = 0  # bit i set when A[i] matched


def align_prefix(A: list[str], B: list[str]) -> Align:
    """Semi-global alignment: consume all of A against a prefix of B.

    Extra words in B are cheap (a rephrased retake usually adds words); words of
    A that are missing or substituted cost more. Ties are broken by more
    matches, then by the latest matched A token. The final token of A may
    match as a fragment ("transis" vs "transistor").
    """
    la, lb = len(A), len(B)
    INS, DEL, SUB = 4, 10, 10
    INF = (10 ** 9, 0, 0, False, 0)
    # cell: (cost, -matches, -last_a, trunc, mask)
    prev = [(b * INS, 0, 1, False, 0) for b in range(lb + 1)]
    key = lambda c: (c[0], c[1], c[2])  # noqa: E731
    for a in range(1, la + 1):
        cur = [INF] * (lb + 1)
        cur[0] = (a * DEL, 0, 1, False, 0)
        for b in range(1, lb + 1):
            ta, tb = A[a - 1], B[b - 1]
            eq = tok_eq(ta, tb)
            fr = False
            if not eq and a == la and len(ta) >= 2 and is_prefix_fragment(ta, tb):
                eq, fr = True, True
            d = prev[b - 1]
            diag = (d[0], d[1] - 1, -(a - 1), fr, d[4] | (1 << (a - 1))) if eq else (d[0] + SUB, d[1], d[2], d[3], d[4])
            up = prev[b]
            dele = (up[0] + DEL, up[1], up[2], up[3], up[4])
            le = cur[b - 1]
            ins = (le[0] + INS, le[1], le[2], le[3], le[4])
            cur[b] = min(diag, dele, ins, key=key)
        prev = cur
    best_b = min(range(lb + 1), key=lambda b: (prev[b][0], prev[b][1], prev[b][2], b))
    c = prev[best_b]
    last_a = -c[2] if c[1] < 0 else -1
    return Align(matched=-c[1], cost=c[0], last_a=last_a, b_end=best_b, trunc=c[3], mask=c[4])


# --------------------------------------------------------------------------- cues


def find_cues(words, toks: list[str], starts: list[bool]) -> list[dict]:
    """Find correction cues / recording commentary spans.

    Strong cues ("let me say that again", "take two") count anywhere. Weak
    words ("wait", "sorry") count only when they form a whole spoken unit on
    their own, or sit next to a strong cue.
    """
    n = len(toks)
    text_parts, offsets = [], []
    pos = 0
    for k, t in enumerate(toks):
        offsets.append(pos)
        text_parts.append(t)
        pos += len(t) + 1
    joined = " ".join(text_parts)

    def tok_at(ch: int) -> int:
        lo, hi = 0, n - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if offsets[mid] <= ch:
                lo = mid
            else:
                hi = mid - 1
        return lo

    spans: list[dict] = []
    covered = [False] * n
    for m in _STRONG_RE.finditer(joined):
        s, e = tok_at(m.start()), tok_at(m.end() - 1) + 1
        # absorb adjacent weak words in the same unit ("wait, let me say that again")
        while s > 0 and not starts[s] and toks[s - 1] in WEAK_CUE_WORDS:
            s -= 1
        if s > 0 and starts[s] is False and toks[s - 1] in WEAK_CUE_WORDS:
            s -= 1
        while e < n and not starts[e] and toks[e] in WEAK_CUE_WORDS:
            e += 1
        spans.append({"start": s, "end": e, "strength": "strong", "text": m.group(0)})
        for k in range(s, e):
            covered[k] = True
    # Weak-only units
    k = 0
    while k < n:
        if starts[k]:
            e = unit_end_index(starts, k)
            unit = toks[k:e]
            if (unit and len(unit) <= 5 and all(t in WEAK_CUE_WORDS or not t for t in unit)
                    and any(t in WEAK_TRIGGERS for t in unit) and not any(covered[k:e])):
                spans.append({"start": k, "end": e, "strength": "weak", "text": " ".join(unit)})
            k = e
        else:
            k += 1
    spans.sort(key=lambda s: s["start"])
    merged: list[dict] = []
    for s in spans:
        if merged and s["start"] <= merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], s["end"])
            if s["strength"] == "strong":
                merged[-1]["strength"] = "strong"
            merged[-1]["text"] += " / " + s["text"]
        else:
            merged.append(dict(s))
    return merged


# --------------------------------------------------------------------------- main detection


def detect(words, punctuated: bool, unit_map: list[dict] | None = None) -> dict:
    """Run all detectors. `unit_map` (from script alignment) is optional."""
    n = len(words)
    toks = [norm(w.text) for w in words]
    starts = unit_starts(words, punctuated)
    cues = find_cues(words, toks, starts)
    in_cue = [False] * n
    for c in cues:
        for k in range(c["start"], c["end"]):
            in_cue[k] = True
    is_filler = [t in FILLERS for t in toks]

    # Core positions: the words that carry content (not fillers, not cue words).
    C = [k for k in range(n) if toks[k] and not in_cue[k] and not is_filler[k]]
    ctoks = [toks[k] for k in C]
    pos_of = {k: p for p, k in enumerate(C)}

    def start_c(p: int) -> bool:
        k = C[p]
        if starts[k]:
            return True
        # a cue or filler run that ends a unit right before this word also counts
        j = k - 1
        while j >= 0 and (in_cue[j] or is_filler[j]):
            if starts[j] or is_terminal(words[j].text):
                return True
            j -= 1
        return j < 0

    def unit_end_core(p: int) -> int:
        """Core position just past the unit containing core position p."""
        e = unit_end_index(starts, C[p])
        q = p + 1
        while q < len(C) and C[q] < e:
            q += 1
        return q

    def cue_between(k1: int, k2: int) -> dict | None:
        for c in cues:
            if c["start"] >= k1 and c["end"] <= k2 + 1 and c["start"] < k2:
                return c
        return None

    def script_idx(k: int) -> int | None:
        if not unit_map:
            return None
        for u in unit_map:
            if u["start"] <= k < u["end"]:
                return u.get("script") if u.get("score", 0) >= 70 else None
        return None

    def evaluate(p: int, q: int) -> dict | None:
        A = ctoks[p:q]
        la = len(A)
        if la == 0:
            return None
        a_first, a_last = words[C[p]], words[C[q - 1]]
        a_terminal = is_terminal(a_last.text)
        a_trunc = is_truncated(a_last.text)
        # A complete sentence that does not start at a sentence boundary is a callback, not a retake.
        if not start_c(p) and any(is_terminal(words[C[x]].text) for x in range(p, q)):
            return None  # starts mid-sentence but spans a sentence end: not a restart
        if la <= 3 and (A[-1] in RHETORICAL_LINKS or A[0] in RHETORICAL_LINKS) and not a_trunc:
            return None  # "bigger and bigger", "step by step"
        B = ctoks[q: q + la + 4]
        m = align_prefix(A, B)
        score = m.matched / la
        b_unit_end = unit_end_core(q)
        Bu = ctoks[q:b_unit_end]
        short_b = False
        rscore = 0.0
        if 0 < len(Bu) < la and m.b_end <= len(Bu):
            r = align_prefix(Bu, A)
            rscore = r.matched / len(Bu)
            b_last = words[C[b_unit_end - 1]]
            b_done = is_terminal(b_last.text) and not is_truncated(b_last.text)
            if rscore >= 0.8 and r.last_a == len(Bu) - 1:
                short_b = True
                # Only treat the later attempt as abandoned if it trails off or ends the recording/section.
                after = C[b_unit_end] if b_unit_end < len(C) else None
                gap_after = (words[after].start - b_last.end) if after is not None else 99.0
                if b_done and gap_after < 1.0 and after is not None:
                    short_b = rscore >= 0.99 and len(Bu) >= 3  # e.g. "The sensor measures." then more content
        min_score = 1.0 if la <= 2 else 0.6
        if score < min_score and not short_b:
            return None
        tail = 0 if m.trunc else max(0, la - 1 - m.last_a)
        signals = []
        conf = 0.25 + 0.6 * max(score, rscore * 0.95 if short_b else 0)
        incomplete = a_trunc
        gap_before_b = words[C[q]].start - words[C[q] - 1].end if C[q] > 0 else 0
        if not a_terminal and not a_trunc and gap_before_b >= 0.5:
            incomplete = True
        if a_trunc:
            signals.append("earlier attempt was cut off")
        elif incomplete:
            signals.append("speaker paused and restarted")
        if incomplete:
            conf += 0.12
        cue = cue_between(C[q - 1], C[q])
        if cue:
            conf += 0.15 if cue["strength"] == "strong" else 0.08
            signals.append(f'correction cue: "{cue["text"]}"')
        if gap_before_b >= 0.35:
            conf += 0.04
        if short_b:
            b_last = words[C[b_unit_end - 1]]
            if is_truncated(b_last.text) or b_unit_end >= len(C) or not is_terminal(b_last.text):
                conf += 0.12
            signals.append("final attempt was cut off")
        unmatched = [A[x] for x in range(la) if not (m.mask >> x) & 1 and not (x == la - 1 and m.trunc)]
        unmatched_content = [t for t in unmatched if t not in STOPWORDS]
        strong_cue = bool(cue and cue["strength"] == "strong")
        if unmatched_content and strong_cue and len(unmatched_content) <= max(1, la // 4):
            signals.append("reworded after the correction")
        elif unmatched_content and not short_b:
            # The earlier attempt says something the later one does not: likely a different idea.
            conf -= 0.4 if (a_terminal and not a_trunc) else 0.15
            signals.append("the two versions say different things")
        elif tail > 0 and not short_b:
            conf -= 0.08
        if la <= 2:
            conf -= 0.1
        elif la >= 5:
            conf += 0.05
        probs = [words[C[x]].prob for x in range(p, min(len(C), q + la))]
        if probs and sum(probs) / len(probs) < 0.45:
            conf -= 0.08
            signals.append("low transcription confidence")
        sa, sb = script_idx(C[p]), script_idx(C[q])
        if sa is not None and sb is not None:
            if sa == sb:
                conf += 0.1
                signals.append("both attempts match the same script line")
            else:
                conf -= 0.4
                signals.append("attempts match different script lines")
        if not punctuated:
            conf -= 0.08  # sentence boundaries are guessed from pauses, so be more cautious
        conf = max(0.0, min(0.99, conf))
        if conf < 0.42:
            return None
        return {"q": q, "score": round(score, 2), "conf": conf, "short_b": short_b, "signals": signals,
                "b_end": q + max(m.b_end, 1), "b_unit_end": b_unit_end, "cue": cue,
                "a_complete": a_terminal and not a_trunc}

    # ---- find restart links (nearest valid restart for each start), left to right
    links: dict[int, dict] = {}
    p = 0
    L = len(C)
    while p < L - 1:
        found = None
        for q in range(p + 1, min(L, p + MAX_WINDOW_WORDS)):
            if words[C[q]].start - words[C[p]].start > MAX_WINDOW_S:
                break
            # Anchor: the restart begins with the same two words...
            anchor = tok_eq(ctoks[p], ctoks[q]) and q + 1 < L and p + 1 < q and tok_eq(ctoks[p + 1], ctoks[q + 1])
            # ...or, at sentence starts, with a swapped first word ("The computer..." -> "Your computer...").
            if not anchor and start_c(p) and start_c(q) and q + 2 < L and p + 2 < q:
                anchor = tok_eq(ctoks[p + 1], ctoks[q + 1]) and tok_eq(ctoks[p + 2], ctoks[q + 2])
            if not anchor:
                continue  # single-word repeats are handled by the stutter detector
            info = evaluate(p, q)
            if info:
                found = info
                break
        if found:
            links[p] = found
            p = found["q"]
        else:
            p += 1

    # ---- chain links into retake groups
    edits: list[Edit] = []
    targets = {v["q"] for v in links.values()}
    gid = 0
    removed_by_retake = [False] * n
    for p0 in sorted(links):
        if p0 in targets:
            continue
        chain = [p0]
        infos = []
        cur = p0
        while cur in links:
            infos.append(links[cur])
            cur = links[cur]["q"]
            chain.append(cur)
        last = chain[-1]
        last_info = infos[-1]
        end_last_core = max(last_info["b_unit_end"], last_info["b_end"])
        end_last_core = min(end_last_core, len(C))
        end_word = C[end_last_core - 1] + 1 if end_last_core > 0 else C[last] + 1
        # Attempt spans (word indices). Earlier attempts end at their last core word before the next restart.
        attempts = []
        for k, ps in enumerate(chain):
            if k < len(chain) - 1:
                q = chain[k + 1]
                s, e = C[ps], C[q - 1] + 1
                complete = is_terminal(words[e - 1].text) and not is_truncated(words[e - 1].text)
            else:
                s, e = C[ps], end_word
                complete = not last_info["short_b"] and not is_truncated(words[e - 1].text)
            attempts.append({"start": s, "end": e, "complete": complete,
                             "text": " ".join(w.text for w in words[s:e])})
        if attempts[-1]["complete"]:
            win = len(attempts) - 1
        else:
            cands = [k for k in range(len(attempts) - 1) if attempts[k]["complete"]]
            win = cands[-1] if cands else max(range(len(attempts)), key=lambda k: (attempts[k]["end"] - attempts[k]["start"], k))
        conf = min(i["conf"] for i in infos)
        signals = []
        for i in infos:
            for s in i["signals"]:
                if s == "final attempt was cut off" and win == len(attempts) - 1:
                    continue
                if s not in signals:
                    signals.append(s)
        removed_complete = any(a["complete"] for k, a in enumerate(attempts) if k != win)
        category = "repeated_takes" if removed_complete or len(attempts) > 2 else "false_starts"
        nrest = len(attempts) - 1
        if win == len(attempts) - 1:
            reason = (f"Said {len(attempts)} times; keeping the last complete take."
                      if nrest > 1 else "Restarted this line; keeping the final complete take.")
        else:
            reason = "The final attempt was cut off, so the earlier complete take is kept."
        gid += 1
        e = Edit(id=f"r{gid}", kind="retake", category=category, confidence=conf, reason=reason,
                 attempts=attempts, default_take=win, range=(attempts[0]["start"], attempts[-1]["end"]),
                 signals=signals)
        edits.append(e)
        for k in range(e.range[0], e.range[1]):
            in_win = attempts[win]["start"] <= k < attempts[win]["end"]
            if not in_win:
                removed_by_retake[k] = True

    # ---- script-guided retakes: consecutive units matching the same script line
    if unit_map:
        um = sorted(unit_map, key=lambda u: u["start"])
        k = 0
        while k < len(um) - 1:
            u1, u2 = um[k], um[k + 1]
            same = (u1.get("script") is not None and u1.get("script") == u2.get("script")
                    and u1.get("score", 0) >= 70 and u2.get("score", 0) >= 70)
            overlapping = any(removed_by_retake[x] for x in range(u1["start"], u2["end"]))
            if same and not overlapping:
                t1 = " ".join(w.text for w in words[u1["start"]:u1["end"]])
                t2 = " ".join(w.text for w in words[u2["start"]:u2["end"]])
                c1 = is_terminal(words[u1["end"] - 1].text) and u1.get("score", 0) >= 70
                c2 = u2.get("score", 0) >= 70 and not is_truncated(words[u2["end"] - 1].text)
                win = 1 if c2 or not c1 else 0
                if u2.get("score", 0) + 15 < u1.get("score", 0) and c1:
                    win = 0
                conf = 0.62 + (0.1 if cue_between(u1["end"] - 1, u2["start"]) else 0)
                gid += 1
                edits.append(Edit(
                    id=f"r{gid}", kind="retake", category="repeated_takes", confidence=conf,
                    reason="Both sentences match the same line in your script; keeping the "
                           + ("later" if win == 1 else "earlier, closer") + " take.",
                    attempts=[{"start": u1["start"], "end": u1["end"], "complete": c1, "text": t1},
                              {"start": u2["start"], "end": u2["end"], "complete": c2, "text": t2}],
                    default_take=win, range=(u1["start"], u2["end"]), signals=["script match"]))
                for x in range(u1["start"], u2["end"]):
                    in_win = (u2 if win else u1)["start"] <= x < (u2 if win else u1)["end"]
                    if not in_win:
                        removed_by_retake[x] = True
                k += 2
            else:
                k += 1

    # ---- cues not already inside a retake group become commentary edits
    group_ranges = [e.range for e in edits if e.kind == "retake"]
    cid = 0
    for c in cues:
        if any(r[0] <= c["start"] and c["end"] <= r[1] for r in group_ranges):
            continue
        whole_unit = starts[c["start"]] and (c["end"] >= n or starts[c["end"]])
        if c["strength"] == "strong":
            conf = 0.86 if whole_unit else 0.66
        else:
            conf = 0.58
        cid += 1
        edits.append(Edit(id=f"c{cid}", kind="commentary", category="commentary", confidence=conf,
                          reason=f'Recording commentary: "{c["text"]}"', span=(c["start"], c["end"])))

    # ---- stutters: repeated single words and cut-off fragments
    sid = 0
    for k in range(n - 1):
        if removed_by_retake[k] or in_cue[k] or is_filler[k]:
            continue
        a, b = toks[k], toks[k + 1]
        if not a or not b:
            continue
        gap = words[k + 1].start - words[k].end
        if gap > 0.6:
            continue
        conf, reason = None, None
        if a == b:
            if a in INTENSIFIERS or words[k].text.strip().endswith(",") or is_terminal(words[k].text):
                continue
            if a in GRAMMATICAL_DOUBLES:
                conf, reason = 0.5, f'Repeated word "{a}" (could be correct English)'
            else:
                conf, reason = 0.88, f'Repeated word "{a}"'
        elif is_prefix_fragment(a, b) and (is_truncated(words[k].text) or (len(a) >= 2 and words[k].prob < 0.5)):
            conf, reason = 0.85 if is_truncated(words[k].text) else 0.6, f'Cut-off word "{words[k].text}" before "{b}"'
        if conf is not None:
            sid += 1
            edits.append(Edit(id=f"s{sid}", kind="stutter", category="stutters", confidence=conf,
                              reason=reason, span=(k, k + 1)))

    # ---- fillers (merge consecutive)
    fid = 0
    k = 0
    while k < n:
        if is_filler[k] and not removed_by_retake[k] and not in_cue[k]:
            e = k + 1
            while e < n and is_filler[e]:
                e += 1
            soft = all(toks[x] in SOFT_FILLERS for x in range(k, e))
            fid += 1
            txt = " ".join(words[x].text for x in range(k, e))
            edits.append(Edit(id=f"f{fid}", kind="filler", category="filler_words",
                              confidence=0.7 if soft else 0.92, reason=f'Filler: "{txt}"', span=(k, e)))
            k = e
        else:
            k += 1

    return {
        "edits": [e.to_dict() for e in edits],
        "cues": cues,
        "unit_starts": [k for k in range(n) if starts[k]],
    }
