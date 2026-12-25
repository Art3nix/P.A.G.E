"""Fitting text to Discord and to speech, and the rule for who is being spoken to."""

import pytest

from page.adapters.discord.text import LONGEST_MESSAGE, literally
from page.adapters.speech.text import (
    LONGEST_SPOKEN,
    addressed,
    for_speech,
    split_message,
    spoken_pieces,
)


def test_long_text_is_split_without_losing_words() -> None:
    text = " ".join(f"word{number}" for number in range(1000))
    parts = split_message(text, LONGEST_MESSAGE)
    assert len(parts) > 1
    assert max(map(len, parts)) <= LONGEST_MESSAGE
    assert " ".join(parts) == text
    assert split_message("a" * 5000, LONGEST_MESSAGE) == ["a" * 1900, "a" * 1900, "a" * 1200]
    assert split_message("one\ntwo three", 9) == ["one", "two three"]
    assert split_message("  ", 9) == []


@pytest.mark.parametrize(
    ("said", "alone", "with_others"),
    [
        ("Hey Page, how are you?", "how are you?", "how are you?"),
        ("Haypage leave the call", "leave the call", "leave the call"),
        ("Paige. Leave the call.", "Leave the call.", "Leave the call."),
        ("Page start a timer", "Page start a timer", "start a timer"),
        ("Page five is missing", "Page five is missing", "five is missing"),
        ("Hey Page!", "", ""),
        ("Pages are missing", "Pages are missing", None),
        ("How are you?", "How are you?", None),
    ],
)
def test_who_is_spoken_to(said: str, alone: str, with_others: str | None) -> None:
    assert addressed(said, alone=True) == alone
    assert addressed(said, alone=False) == with_others


def test_speech_leaves_out_formatting() -> None:
    text = "**Done.** See [the plan](https://example.org/x) or https://example.org\n```code```"
    assert for_speech(text, "here") == "Done. See the plan or a link."
    assert for_speech("# Tea\n\n- green\n- black!", "here") == "Tea. green. black!"
    shortened = for_speech("word " * 1000, "on the screen")
    assert len(shortened) < LONGEST_SPOKEN + 50
    assert shortened.endswith("The rest is on the screen.")


@pytest.mark.parametrize(
    "pieces",
    [
        [],
        ["Done."],
        ["Done. The tea is on the list.", "Anything else that you need?", "3.5 litres."],
        ["You see Dr. Novak at 2 p.m. Bring the form.", "She said “hurry up!”", "Shall I go on?"],
        [
            "Between the two calls,",
            f"there is{' very' * 30} little time.",
            "So, eat early, please.",
        ],
        [f"There is{' very' * 30} little time, I am afraid."],
    ],
)
def test_an_answer_is_spoken_in_sentences(pieces: list[str]) -> None:
    assert spoken_pieces(" ".join(pieces)) == pieces


def test_nothing_can_hide_in_an_approval() -> None:
    assert literally("||secret|| [ok](http://x)") == (r"\|\|secret\|\| \[ok\]\(http\://x\)")
