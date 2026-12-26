"""What counts as an interruption while P.A.G.E speaks."""

import pytest

from page.adapters.speech.text import is_echo, talks_over, wants_quiet

SAYING = "Your meeting with the gardener is at five. Shall I remind you to bring the plans?"


@pytest.mark.parametrize(
    "heard",
    [
        "What about tomorrow?",
        "No, make it six.",
        "No, the meeting with the gardener is at six.",
        "is at five what about tomorrow then",
        "Page, louder.",
        "Hey Page!",
        "Stop.",
        "Page, stop.",
        "Page stop",
        "Okay, wait a second.",
    ],
)
def test_a_few_words_or_its_name_or_stop_interrupt(heard: str) -> None:
    assert talks_over(heard, SAYING)


@pytest.mark.parametrize("heard", ["", "Yes.", "Yeah, okay.", "Thank you."])
def test_a_cough_or_a_nod_does_not(heard: str) -> None:
    assert not talks_over(heard, SAYING)


@pytest.mark.parametrize(
    "heard",
    [
        "Your meeting with the gardener is at five.",
        "meeting with the garden is at five shall I",
        "remind you to bring the plants",
        "Eating with the gardener is at 5, Chella reminded you",
    ],
)
def test_its_own_voice_from_the_speakers_does_not(heard: str) -> None:
    assert not talks_over(heard, SAYING)
    assert is_echo(heard, SAYING)
    assert talks_over(heard, "Something else entirely.")


def test_only_a_plain_stop_asks_for_silence() -> None:
    assert wants_quiet("stop talking, please")
    assert wants_quiet("Hold on a moment.")
    assert not wants_quiet("stop the focus timer")
    assert not wants_quiet("wait, what about tomorrow")
    assert not wants_quiet("")


def test_a_short_reply_is_never_taken_for_its_own_voice() -> None:
    assert not is_echo("the plans", SAYING)
    assert not is_echo("Yes, please remind me", SAYING)
    assert not is_echo("", SAYING)
