"""Script-guided editing (spec section 6)."""
from finaltake.engine import script as sm
from finaltake.engine.text import unit_starts
from finaltake.engine.timeline import build_timeline, resolve_settings
from finaltake.transcribe import Transcript

from helpers import auto_removed, make_words

SCRIPT = """Transistors are tiny switches.

They turn on and off billions of times per second. That is how a computer thinks.

Next, we will look at memory."""


def _analysis(words, script_text):
    sentences = sm.parse_script(script_text)
    starts = unit_starts(words, True)
    unit_map = sm.align_units(words, [k for k, s in enumerate(starts) if s], sentences)
    out, det = auto_removed(words, unit_map=unit_map)
    edits = det["edits"] + sm.off_script_edits(unit_map, words, det["edits"])
    tr = Transcript(words, "en", "fixture", "x", True)
    return {"duration": words[-1].end + 0.5, "channels": 1, "transcript": tr.to_dict(), "edits": edits,
            "script": {"sentences": sentences, "unit_map": unit_map}}, out


def test_parse_txt_and_srt():
    s = sm.parse_script(SCRIPT)
    assert [x["text"] for x in s][:2] == ["Transistors are tiny switches.",
                                          "They turn on and off billions of times per second."]
    assert s[0]["paragraph"] == 0 and s[1]["paragraph"] == 1 and s[3]["paragraph"] == 2
    srt = "1\n00:00:01,000 --> 00:00:02,000\nHello there.\n\n2\n00:00:02,500 --> 00:00:04,000\nGeneral idea.\n"
    assert [x["text"] for x in sm.parse_script(srt, "a.srt")] == ["Hello there.", "General idea."]


def test_script_guided_retakes_and_coverage():
    words = make_words("Transistors are tiny switches. They turn on and off billions of times. "
                       "They turn on and off billions of times per second. That is how a computer thinks.")
    a, out = _analysis(words, SCRIPT)
    assert out == ("Transistors are tiny switches. They turn on and off billions of times per second. "
                   "That is how a computer thinks.")
    t = build_timeline(a, resolve_settings("youtube"), {}, None)
    cov = t["script_coverage"]
    assert [l["status"] for l in cov["lines"]] == ["recorded", "recorded", "recorded", "missing"]
    assert cov["counts"]["missing"] == 1


def test_missing_section_flagged_not_generated():
    words = make_words("Transistors are tiny switches. Next, we will look at memory.")
    a, out = _analysis(words, SCRIPT)
    t = build_timeline(a, resolve_settings("youtube"), {}, None)
    missing = [l["text"] for l in t["script_coverage"]["lines"] if l["status"] == "missing"]
    assert missing == ["They turn on and off billions of times per second.", "That is how a computer thinks."]
    # nothing is synthesised: the edited transcript only contains recorded words
    kept = [w for w in t["words"] if not w["removed"]]
    assert len(kept) == len(words)


def test_paraphrase_is_partial_not_forced():
    words = make_words("Transistors are really small switches. They switch on and off billions of times every second.")
    a, out = _analysis(words, SCRIPT)
    assert out.startswith("Transistors are really small switches.")  # paraphrase kept
    t = build_timeline(a, resolve_settings("youtube"), {}, None)
    st = [l["status"] for l in t["script_coverage"]["lines"][:2]]
    assert all(s in ("recorded", "partial") for s in st)


def test_off_script_commentary_flagged_for_review():
    words = make_words("Transistors are tiny switches. Hang on, my phone is ringing. "
                       "They turn on and off billions of times per second.")
    a, out = _analysis(words, SCRIPT)
    off = [e for e in a["edits"] if e["kind"] == "off_script"]
    assert off and "phone" in off[0]["reason"]
    assert "phone" in out  # flagged for review, not auto-deleted


def test_different_script_lines_are_not_retakes():
    script = "The sensor measures temperature. The sensor measures temperature again later."
    words = make_words("The sensor measures temperature. The sensor measures temperature again later.")
    a, out = _analysis(words, script)
    assert out == "The sensor measures temperature. The sensor measures temperature again later."
