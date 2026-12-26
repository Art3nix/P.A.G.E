"""What is taken off the end of an answer, and what must stay."""

import pytest

from page.core.manner import asks_permission, wants_action, without_extras


@pytest.mark.parametrize(
    ("answer", "kept"),
    [
        (
            "Tomorrow will have light rain.\n\nIf you\u2019d like, I can check a different location"
            " or provide a more detailed forecast.",
            "Tomorrow will have light rain.",
        ),
        (
            "You're welcome. Should you need anything else, I\u2019ll be ready.\n\n"
            "*Note: The current time is 01:15 UTC. Your routine begins at 07:00 UTC.*",
            "You're welcome.",
        ),
        (
            "You have two events.\n\nIf you'd like, I can show you more.\n\n"
            "What would you like to do next?",
            "You have two events.",
        ),
        ("It rains.\n\nLocal time: 02:00.", "It rains."),
        ("It rains.\n\n---\n**Note:** All times are local.", "It rains."),
        ("Done. Would you like to adjust anything in your schedule?", "Done."),
        ("- Dentist\n- Gym\n\nLet me know if you want to change something!", "- Dentist\n- Gym"),
        ("It is at 5. Would you like me to move it?", "It is at 5."),
        ("It is at 5. I can move it if you like.", "It is at 5."),
    ],
)
def test_extras_go(answer: str, kept: str) -> None:
    assert without_extras(answer) == kept


@pytest.mark.parametrize(
    "answer",
    [
        "Would you like me to move it?",
        "There are two. Shall I move the first or the second?",
        "There are two. Which one do you mean?",
        "What would you like to call it?",
        "It is open.\n\nNote: you cannot pay by card there.",
        "Take the train. If you want a window seat, book today.",
        "May I be blunt? It is a poor plan.",
        "- Would you like tea?",
        "First line.\n\n  indented code",
        "",
    ],
)
def test_the_point_of_an_answer_stays(answer: str) -> None:
    assert without_extras(answer) == answer


def test_an_offer_may_be_the_point() -> None:
    answer = "The dentist is at 9. Shall I move it to 10?"
    assert asks_permission(answer)
    assert without_extras(answer, keep_offers=True) == answer
    assert not asks_permission("Which day do you mean?")
    assert not asks_permission("Shall I move the first or the second?")


@pytest.mark.parametrize(
    ("message", "action"),
    [
        ("move the dentist to Friday", True),
        ("Could you move the dentist?", True),
        ("what is on today", False),
        ("Will it rain?", False),
        ("thank you", False),
    ],
)
def test_requests_and_questions_are_told_apart(message: str, action: bool) -> None:
    assert wants_action(message) is action
