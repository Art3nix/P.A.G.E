"""Times, dates and units as a voice should say them."""

import pytest

from page.adapters.speech.aloud import said_aloud
from page.adapters.speech.text import for_speech, is_echo, talks_over


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("At 22:00.", "At 10 PM."),
        ("At 08:05 or 17:30:00", "At 8 oh 5 AM or 5 30 PM"),
        ("12:00, 00:00, 0:15", "noon, midnight, 12 15 AM"),
        ("8:00\u201310:00, 14:00 - 16:00", "8 AM to 10 AM, 2 PM to 4 PM"),
        ("4:30 pm, 5 p.m. today", "4 30 PM, 5 PM today"),
        ("It ends at 5 p.m. Bring tea.", "It ends at 5 PM. Bring tea."),
        ("It ends at 5 p.m.", "It ends at 5 PM."),
        ("on 2030-01-02", "on January 2nd, 2030"),
        ("Wednesday (2030-01-02)", "Wednesday (January 2nd)"),
        ("Wed 2030-01-02 17:30", "Wednesday January 2nd 5 30 PM"),
        ("2030-01-02T08:00", "January 2nd, 2030 8 AM"),
        ("Wed 9 Jan 10:00 to 11:00", "Wednesday January 9th 10 AM to 11 AM"),
        ("Sat, Feb 23", "Saturday, February 23rd"),
        ("0.1 mm of rain, 1 mm of snow", "0.1 millimeters of rain, 1 millimeter of snow"),
        ("3°C and 9°C", "3 and 9 degrees Celsius"),
        ("3\u20139 °C, -3 °C to 2 °C", "3 to 9 degrees Celsius, minus 3 to 2 degrees Celsius"),
        ("5-10 km at 14 km/h", "5 to 10 kilometers at 14 kilometers per hour"),
        ("80% of 1,500 kg", "80 percent of 1,500 kilograms"),
        ("$5, €1, 20 EUR", "5 dollars, 1 euro, 20 euros"),
        ("1 h 30 min, ~5 l", "1 hour 30 minutes, about 5 liters"),
        ("tea & cake, e.g. scones \U0001f600", "tea and cake, for example scones "),
    ],
)
def test_it_is_said_like_a_person_would(written: str, spoken: str) -> None:
    assert said_aloud(written) == spoken
    assert said_aloud(spoken) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "May I help? The sun is out, and I sat down in March.",
        "Version 1.2.3 of file-2 has 5G, 12 monkeys and a 16:9 screen.",
        "Call 555-0100. Room 4-12, then 3 more.",
        "The score was 3-2.",
        "I am here at 5 sharp.",
    ],
)
def test_other_text_stays(text: str) -> None:
    assert said_aloud(text) == text


def test_a_list_from_a_screen_is_spoken_well() -> None:
    text = "**Today:**\n- 10:00\u201311:30: Dentist\n- 17:00: Gym, ~2 km away"
    assert for_speech(text, "here") == (
        "Today: 10 AM to 11 30 AM: Dentist. 5 PM: Gym, about 2 kilometers away."
    )


def test_a_heard_time_is_known_as_its_own_voice() -> None:
    saying = for_speech("Dentist at 10:30, gym at 17:00, call at 18:15.", "here")
    assert is_echo("Dentist at 10:30, gym at 5 p.m., call at 6:15 pm.", saying)
    # One time is not enough to interrupt.
    assert not talks_over("7:45", saying)
