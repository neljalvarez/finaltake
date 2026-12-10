"""Text exports: SRT subtitles, plain transcript, JSON edit decision list.

All timestamps are in the EDITED timeline, so subtitles line up with the
exported audio, not the original recording.
"""
from __future__ import annotations

import time

from .engine.text import is_terminal

MAX_CUE_CHARS = 84
MAX_LINE_CHARS = 42
MAX_CUE_S = 5.5


def _ts(t: float) -> str:
    t = max(0.0, t)
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def kept_words(analysis: dict, timeline: dict) -> list[dict]:
    src = analysis["transcript"]["words"]
    out = []
    for w in timeline["words"]:
        if not w["removed"] and "out_start" in w:
            out.append({"text": src[w["i"]]["text"], "start": w["out_start"], "end": w["out_end"], "i": w["i"]})
    return out


def subtitle_cues(analysis: dict, timeline: dict) -> list[dict]:
    ws = kept_words(analysis, timeline)
    cues: list[dict] = []
    cur: list[dict] = []

    def flush():
        if cur:
            cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": " ".join(w["text"] for w in cur)})
            cur.clear()

    def text_len(ws_):
        return len(" ".join(x["text"] for x in ws_))

    for w in ws:
        if cur:
            if w["start"] - cur[-1]["end"] > 0.8:
                flush()
            elif text_len(cur) + 1 + len(w["text"]) > MAX_CUE_CHARS or w["end"] - cur[0]["start"] > MAX_CUE_S:
                # Prefer breaking after a comma in the second half of the cue.
                cut = None
                for j in range(len(cur) - 1, len(cur) // 2 - 1, -1):
                    if cur[j]["text"].rstrip().endswith((",", ";", ":")):
                        cut = j + 1
                        break
                if cut and cut < len(cur):
                    rest = cur[cut:]
                    del cur[cut:]
                    flush()
                    cur.extend(rest)
                else:
                    flush()
        cur.append(w)
        if is_terminal(w["text"]):
            flush()
    flush()
    # Minimum readable duration, without overlapping the next cue.
    for i, c in enumerate(cues):
        nxt = cues[i + 1]["start"] if i + 1 < len(cues) else timeline["edited_duration"]
        c["end"] = min(max(c["end"], c["start"] + 0.8), max(c["end"], nxt - 0.02))
    return cues


def _wrap(text: str) -> str:
    if len(text) <= MAX_LINE_CHARS:
        return text
    words = text.split()
    best, best_d = None, 1e9
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        d = abs(len(a) - len(b))
        if d < best_d:
            best, best_d = (a, b), d
    return "\n".join(best) if best else text


def to_srt(analysis: dict, timeline: dict) -> str:
    out = []
    for i, c in enumerate(subtitle_cues(analysis, timeline), 1):
        out.append(f"{i}\n{_ts(c['start'])} --> {_ts(c['end'])}\n{_wrap(c['text'])}\n")
    return "\n".join(out)


def to_text(analysis: dict, timeline: dict) -> str:
    ws = kept_words(analysis, timeline)
    para_gap = timeline["settings"]["pause_paragraph"] * 0.9
    parts = []
    for k, w in enumerate(ws):
        parts.append(w["text"])
        if k + 1 < len(ws):
            gap = ws[k + 1]["start"] - w["end"]
            parts.append("\n\n" if is_terminal(w["text"]) and gap >= para_gap else " ")
    return "".join(parts).strip() + "\n"


def to_edl(analysis: dict, timeline: dict, project: dict) -> dict:
    src = analysis["transcript"]["words"]
    edits = []
    for e in analysis["edits"]:
        st = timeline["edit_status"][e["id"]]
        edits.append({**e, "applied": st["applied"], "needs_review": st["review"] and not st["applied"],
                      **({"chosen_take": st["take"]} if "take" in st else {})})
    return {
        "format": "finaltake-edl", "version": 1,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": {"name": project.get("name"), "duration": timeline["original_duration"]},
        "transcription": {k: analysis["transcript"][k] for k in ("engine", "model", "language")},
        "settings": timeline["settings"],
        "edited_duration": timeline["edited_duration"],
        "retained_segments": timeline["segments"],
        "removed_segments": [
            {**c, "reasons": [next((e["reason"] for e in analysis["edits"] if e["id"] == i), "Manual edit")
                              for i in c["edit_ids"]] or ["Pause shortened"]}
            for c in timeline["cuts"]],
        "pauses": timeline["pauses"],
        "edits": edits,
        "words": [{**src[w["i"]], **{k: v for k, v in w.items() if k != "i"}} for w in timeline["words"]],
    }
