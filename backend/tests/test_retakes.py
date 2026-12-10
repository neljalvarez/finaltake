"""Retake / mistake detection on transcripts (spec section 5 and 18)."""
import pytest

from helpers import auto_removed, clean, make_words

SPEC_EXAMPLES = [
    ("The computer is made of... The computer is... Your computer is made of sand, metal, and plastic.",
     "Your computer is made of sand, metal, and plastic."),
    ("Electricity flows through the transis— Electricity flows through the transistor, allowing it to act as a switch.",
     "Electricity flows through the transistor, allowing it to act as a switch."),
    ("This is how computers work. Wait, let me say that again. This is how computers actually work.",
     "This is how computers actually work."),
    ("The Arduino controls the motor. The Arduino controls the motor using a signal from the sensor.",
     "The Arduino controls the motor using a signal from the sensor."),
    ("The sensor measures temperature. The sensor measures—",
     "The sensor measures temperature."),
]


@pytest.mark.parametrize("raw,expected", SPEC_EXAMPLES)
def test_spec_examples(raw, expected):
    out, _ = auto_removed(make_words(raw))
    assert clean(out) == expected


def test_three_consecutive_attempts_keep_last():
    raw = ("A resistor limits current. A resistor limits the current. "
           "A resistor limits the flow of current in a circuit.")
    out, r = auto_removed(make_words(raw))
    assert out == "A resistor limits the flow of current in a circuit."
    g = [e for e in r["edits"] if e["kind"] == "retake"][0]
    assert len(g["attempts"]) == 3 and g["default_take"] == 2


def test_incomplete_final_attempt_keeps_previous_complete():
    out, r = auto_removed(make_words("Voltage pushes electrons through a wire. Voltage pushes elec—"))
    assert out == "Voltage pushes electrons through a wire."
    g = [e for e in r["edits"] if e["kind"] == "retake"][0]
    assert "cut off" in g["reason"]


def test_repeated_individual_words():
    out, _ = auto_removed(make_words("Then the the current flows into the I- I mean the capacitor."))
    assert "the the" not in out
    assert out.startswith("Then the current flows")


def test_slightly_rephrased_attempt():
    raw = "This chip stores data... This chip stores your data permanently."
    out, _ = auto_removed(make_words(raw))
    assert out == "This chip stores your data permanently."


def test_entire_paragraph_restart():
    para = "Transistors are tiny switches. They turn on and off billions of times per second."
    raw = f"{para} <1.2> {para[:-1]}, which is how your computer thinks."
    out, r = auto_removed(make_words(raw))
    assert out == "Transistors are tiny switches. They turn on and off billions of times per second, which is how your computer thinks."


@pytest.mark.parametrize("raw", [
    "It was fast. Really, really fast.",
    "No, no, no. That is not how it works.",
    "It got bigger and bigger and bigger.",
    "Step by step, layer by layer, the chip is built.",
    "Remember the transistor? The transistor is the star of this video.",
])
def test_intentional_repetition_preserved(raw):
    out, r = auto_removed(make_words(raw), sensitivity="high")
    assert out == raw


@pytest.mark.parametrize("raw", [
    "The sensor measures temperature. The sensor measures humidity. The sensor measures pressure.",
    "First we add the flour, then we add the sugar.",
    "The CPU fetches instructions. The CPU decodes instructions. The CPU executes instructions.",
    "We will fight on the beaches. We will fight on the landing grounds.",
    "Copper conducts electricity well. Copper conducts heat well too.",
])
def test_similar_sentences_with_different_ideas_not_deleted(raw):
    out, _ = auto_removed(make_words(raw), sensitivity="high")
    assert out == raw


def test_recording_commentary_removed():
    raw = "Okay, let me try that again. <0.8> Magnets have two poles. Is this thing recording? <0.6> Every magnet has a north pole."
    out, r = auto_removed(make_words(raw))
    assert out == "Magnets have two poles. Every magnet has a north pole."


def test_weak_cue_alone_is_only_flagged_for_review():
    out, r = auto_removed(make_words("Sorry. Magnets have two poles."))
    assert out == "Sorry. Magnets have two poles."
    assert any(e["kind"] == "commentary" and 0.45 <= e["confidence"] < 0.72 for e in r["edits"])


def test_actually_in_normal_speech_is_not_a_cue():
    raw = "This is how computers actually work. Actually, it is simpler than you think."
    out, r = auto_removed(make_words(raw), sensitivity="high")
    assert out == raw


def test_fillers_removed():
    out, _ = auto_removed(make_words("Um, the battery, uh, stores energy. Hmm. It releases it later."))
    assert out == "the battery, stores energy. It releases it later."


def test_audio_with_no_mistakes_has_no_edits():
    raw = ("Light travels incredibly fast. In one second it could circle the Earth seven times. "
           "But even light takes eight minutes to reach us from the Sun.")
    out, r = auto_removed(make_words(raw), sensitivity="high")
    assert out == raw
    assert [e for e in r["edits"] if e["confidence"] >= 0.62] == []


def test_every_edit_has_confidence_and_reason():
    _, r = auto_removed(make_words(SPEC_EXAMPLES[0][0] + " Um, " + SPEC_EXAMPLES[2][0]))
    assert r["edits"]
    for e in r["edits"]:
        assert 0 <= e["confidence"] <= 1 and e["reason"]


def test_retained_words_keep_original_order():
    raw = "One two three. One two three four five. Six seven eight."
    out, _ = auto_removed(make_words(raw))
    toks = out.replace(".", "").split()
    assert toks == ["One", "two", "three", "four", "five", "Six", "seven", "eight"]


def test_unpunctuated_transcript_uses_pauses():
    # pocketsphinx-style output: no punctuation, restarts separated by pauses
    raw = "the motor spins <0.8> the motor spins when current flows <0.8> through the coil"
    out, _ = auto_removed(make_words(raw), punctuated=False)
    assert out == "the motor spins when current flows through the coil"


# --------------------------------------------------------------------------- false-positive tracking

CLEAN_NARRATION = """
Every computer starts with sand. Sand is mostly silicon dioxide. Engineers purify the silicon until it is
almost perfect. The silicon is grown into a crystal called an ingot. The ingot is sliced into thin wafers.
Each wafer becomes hundreds of chips. A chip contains billions of transistors. A transistor is a tiny
switch. The switch can be on or off. On means one and off means zero. Ones and zeros make up every number.
Every number can represent a letter, a color, or a sound. That is the whole trick. The CPU reads these
numbers very quickly. The CPU follows instructions one at a time. Each instruction is simple. Add two
numbers. Compare two numbers. Move a number somewhere else. But the CPU does this billions of times per
second. Memory holds the numbers the CPU is working on. Memory is fast, but it forgets everything when the
power goes out. Storage is slower, but it remembers. Your photos live in storage. Your open apps live in
memory. When you open an app, it moves from storage to memory. That is why apps take a moment to load.
Now, what about the screen? The screen is a grid of pixels. Each pixel has a red, a green, and a blue part.
Mix them, and you get any color. The graphics chip decides the color of every pixel. It does this sixty
times per second, or more. So the next time your computer feels slow, remember what it is doing. It is
flipping billions of switches, every second, just for you. And it all started with sand. Really, really
ordinary sand. The kind you find on a beach. The kind you probably got in your shoes last summer.
"""


def test_false_positive_rate_on_clean_narration():
    words = make_words(" ".join(CLEAN_NARRATION.split()))
    for sens in ("low", "medium", "high"):
        out, r = auto_removed(words, sensitivity=sens)
        removed = len(words) - len(out.split())
        fp_rate = removed / len(words)
        print(f"false-positive word rate at {sens}: {fp_rate:.2%} ({removed}/{len(words)})")
        assert removed == 0, f"removed valid narration at {sens}: {r['edits']}"


def test_regression_reworded_take_after_explicit_cue():
    # Found while building the landing-page demo: a small rewording ("per" -> "every") after
    # "let me say that again" must not block the retake.
    raw = ("It adds numbers billions of times per sec— <0.5> It adds numbers billions of times per second. "
           "Wait, let me say that again. <1.1> It adds numbers billions of times every second.")
    out, _ = auto_removed(make_words(raw))
    assert out == "It adds numbers billions of times every second."
