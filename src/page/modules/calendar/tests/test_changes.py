"""Changing the calendar through its tools, with an invented calendar service behind them."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fake_calendar import HOME, FakeProvider
from fakes import FakeClock, source

from page.core.config import Settings
from page.core.errors import PageError
from page.core.modules import Modules
from page.core.ports import RemoteCalendar, RemoteObject
from page.core.registry import Access
from page.core.runner import ToolRunner
from page.modules.calendar import register
from page.modules.calendar.models import Changed, DayName, EventList

# Wednesday 9 January 2030, 09:00 in New York.
NOW = datetime(2030, 1, 9, 14, tzinfo=UTC)
FIRST = f"{HOME}0.ics"


class Desk:
    """The owner's side: every change is shown first, and then approved."""

    def __init__(self, folder: Path) -> None:
        self.clock = FakeClock(NOW)
        self.provider = FakeProvider()
        self.modules = Modules(
            Settings(data_dir=folder, timezone="America/New_York"),
            self.clock,
            [source("calendar", lambda registry: register(registry, self.provider))],
        )
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)

    def load(self, *texts: str) -> None:
        self.provider.load(*texts)
        self.sync()

    def sync(self) -> None:
        self.runner.run("calendar_sync", {})

    def preview(self, tool: str, **arguments: object) -> str:
        with pytest.raises(PageError) as caught:
            self.runner.run(f"calendar_{tool}", arguments)
        assert caught.value.code == "approval_required", caught.value.message
        return caught.value.message

    def approve(self, tool: str, **arguments: object) -> str:
        result = self.runner.run(f"calendar_{tool}", arguments, approved=True)
        assert isinstance(result, Changed)
        return result.done

    def do(self, tool: str, **arguments: object) -> str:
        self.preview(tool, **arguments)
        return self.approve(tool, **arguments)

    def problem(self, tool: str, *, approved: bool = False, **arguments: object) -> str:
        with pytest.raises(PageError) as caught:
            self.runner.run(f"calendar_{tool}", arguments, approved=approved)
        return caught.value.code

    def week(self) -> list[str]:
        """What the copy says. It must be the same after reading everything again."""
        before = self._week()
        self.sync()
        assert self._week() == before
        return before

    def _week(self) -> list[str]:
        result = self.runner.run("calendar_week", {})
        assert isinstance(result, EventList)
        return [
            f"{item.when}|{item.title}{f'|{item.place}' if item.place else ''}"
            for item in result.events
        ]


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    desk = Desk(tmp_path / "data")
    desk.sync()
    return desk


def event(start: str, end: str, title: str, *more: str) -> str:
    return calendar_text(
        "BEGIN:VEVENT",
        "UID:1",
        f"DTSTART{start}",
        f"DTEND{end}",
        f"SUMMARY:{title}",
        *more,
        "END:VEVENT",
    )


def calendar_text(*lines: str) -> str:
    return "\r\n".join(
        ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Test//EN", *lines, "END:VCALENDAR", ""]
    )


DENTIST = event(":20300109T200000Z", ":20300109T210000Z", "Dentist", "LOCATION:Main Street 1")
STAND_UP = event(
    ";TZID=America/New_York:20300101T100000",
    ";TZID=America/New_York:20300101T103000",
    "Stand-up",
    "RRULE:FREQ=DAILY;COUNT=12",
)


def test_every_change_is_private_and_needs_approval(desk: Desk) -> None:
    for name in ("add", "fit", "change", "delete"):
        tool = desk.modules.tool(f"calendar_{name}")
        assert tool.private
        assert tool.access is Access.NEEDS_APPROVAL


def test_adding_an_event(desk: Desk) -> None:
    gym = {"title": "Gym", "day": "2030-01-10", "time": "18:00", "hours": 2, "place": "Main Street"}
    assert desk.preview("add", **gym) == (
        "Add “Gym” to the calendar Home: Thu 10 Jan 18:00 to 20:00 (2 h), at Main Street."
    )
    assert desk.provider.changes == []
    assert desk.approve("add", **gym) == (
        "Added to the calendar Home: Thu 10 Jan 18:00 to 20:00: Gym (Main Street)"
    )
    assert desk.week() == ["Thu 10 Jan 18:00 to 20:00|Gym|Main Street"]


def test_an_all_day_event_and_one_of_unknown_length(desk: Desk) -> None:
    desk.do("add", title="Trip", day="2030-01-10", last_day="2030-01-12")
    assert desk.preview("add", title="Lunch", day="2030-01-11", time="12:00") == (
        "Add “Lunch” to the calendar Home: Fri 11 Jan 12:00 to 13:00 (1 h). All day then: “Trip”."
    )
    desk.approve("add", title="Lunch", day="2030-01-11", time="12:00")
    assert desk.week() == [
        "Thu 10 Jan to Sat 12 Jan, all day|Trip",
        "Fri 11 Jan 12:00 to 13:00|Lunch",
    ]


def test_a_time_in_summer_is_right_in_winter(desk: Desk) -> None:
    desk.do("add", title="Picnic", day="2030-07-04", time="12:00")
    [item] = desk.provider.calendars[0].objects
    assert "DTSTART;TZID=America/New_York:20300704T120000" in item.text
    assert "BEGIN:VTIMEZONE" in item.text
    # At 02:30 on 10 March 2030, the clocks have just gone from 02:00 to 03:00.
    assert desk.problem("add", title="Early", day="2030-03-10", time="02:30") == (
        "calendar_time_invalid"
    )


def test_a_change_says_what_it_overlaps_with(desk: Desk) -> None:
    desk.load(DENTIST)
    text = desk.preview("add", title="Call", day="2030-01-09", time="15:30")
    assert "It overlaps with: Wed 9 Jan 15:00 to 16:00: Dentist (Main Street 1)." in text


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        ({"day": "2030-01-09", "time": "08:00"}, "calendar_in_the_past"),
        ({"day": "2030-01-08"}, "calendar_in_the_past"),
        ({"day": "2032-01-08"}, "calendar_out_of_range"),
        ({"day": "2030-01-10", "calendar": "Nowhere"}, "calendar_unknown"),
        ({"day": "2030-01-10", "hours": 1}, "input_invalid"),
        ({"day": "2030-01-10", "time": "10:00Z"}, "input_invalid"),
        ({"day": "2030-01-10", "last_day": "2030-01-09"}, "input_invalid"),
        ({"day": "2030-01-10", "time": "10:00", "last_day": "2030-01-11"}, "input_invalid"),
        ({"day": "2030-01-10", "title": "A\nB"}, "input_invalid"),
    ],
)
def test_impossible_events_are_refused(desk: Desk, arguments: dict[str, object], code: str) -> None:
    with pytest.raises(PageError) as caught:
        desk.runner.run("calendar_add", {"title": "Gym", **arguments})
    assert caught.value.code == code
    assert desk.provider.changes == []


def test_it_finds_time_and_adds_the_event_there(desk: Desk) -> None:
    desk.load(event(":20300109T230000Z", ":20300110T013000Z", "Dinner"))
    gym = {"title": "Gym", "hours": 2, "from_hour": 17, "last_day": "2030-01-11"}
    assert desk.preview("fit", **gym) == (
        "Add “Gym” to the calendar Home: Thu 10 Jan 17:00 to 19:00 (2 h)."
        " Also free: Fri 11 Jan 17:00 to 19:00."
    )
    # What was shown is added, even if an earlier time has become free or time has passed.
    desk.clock.advance(timedelta(hours=1))
    desk.approve("fit", **gym)
    assert desk.week()[1] == "Thu 10 Jan 17:00 to 19:00|Gym"


def test_time_for_something_starts_now_at_the_earliest(desk: Desk) -> None:
    desk.clock.advance(timedelta(minutes=2))
    assert "Wed 9 Jan 09:05 to 10:05" in desk.preview("fit", title="Walk")
    assert "Fri 11 Jan 08:00" in desk.preview("fit", title="Walk", first_day="2030-01-11")
    assert desk.problem("fit", title="Walk", hours=15) == "calendar_no_time"
    assert desk.problem("fit", title="Walk", last_day="2030-01-08") == "calendar_out_of_range"
    assert desk.problem("fit", title="Walk", last_day="2030-06-08") == "calendar_out_of_range"
    assert desk.problem("fit", title="Walk", from_hour=9, to_hour=9) == "input_invalid"


def test_a_time_that_was_taken_meanwhile_is_not_used(desk: Desk) -> None:
    desk.preview("fit", title="Gym", last_day="2030-01-09")
    desk.load(event(":20300109T143000Z", ":20300109T150000Z", "Call"))
    assert desk.problem("fit", approved=True, title="Gym", last_day="2030-01-09") == (
        "calendar_changed"
    )
    assert desk.provider.changes == []


def test_moving_an_event_keeps_everything_else(desk: Desk) -> None:
    desk.load(
        event(
            ";TZID=Europe/London:20300109T200000",
            ";TZID=Europe/London:20300109T210000",
            "Dentist",
            "DESCRIPTION:Bring the old X-ray",
            "X-SOMETHING;X-ODD=1:kept",
            "SEQUENCE:4",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            "TRIGGER:-PT30M",
            "END:VALARM",
        )
    )
    assert desk.preview("change", event="dentist", new_day="2030-01-11") == (
        "Change “Dentist” in the calendar Home. From: Wed 9 Jan 15:00 to 16:00."
        " To: Fri 11 Jan 15:00 to 16:00 (1 h)."
    )
    assert desk.approve("change", event="dentist", new_day="2030-01-11") == (
        "Changed. It is now Fri 11 Jan 15:00 to 16:00: Dentist"
    )
    assert desk.week() == ["Fri 11 Jan 15:00 to 16:00|Dentist"]
    text = desk.provider.text(FIRST)
    for part in (
        "DTSTART;TZID=Europe/London:20300111T200000",
        "DESCRIPTION:Bring the old X-ray",
        "X-SOMETHING;X-ODD=1:kept",
        "TRIGGER:-PT30M",
        "SEQUENCE:5",
    ):
        assert part in text


def test_changing_the_length_the_title_and_the_place(desk: Desk) -> None:
    desk.load(
        event(
            ":20300109T200000Z",
            ":20300109T210000Z",
            "Dentist",
            "LOCATION:Main Street 1",
            "X-APPLE-STRUCTURED-LOCATION;VALUE=URI:geo:1,2",
        )
    )
    changes = {"minutes": 90, "new_title": "Dental check", "new_place": "Side Street 2"}
    assert desk.preview("change", event="dentist appointment", **changes) == (
        "Change “Dentist” in the calendar Home. From: Wed 9 Jan 15:00 to 16:00."
        " To: Wed 9 Jan 15:00 to 16:30 (1 h 30 min). New title: “Dental check”."
        " New place: Side Street 2."
    )
    desk.approve("change", event="dentist appointment", **changes)
    assert desk.week() == ["Wed 9 Jan 15:00 to 16:30|Dental check|Side Street 2"]
    assert "geo:1,2" not in desk.provider.text(FIRST)
    assert "It loses its place." in desk.preview("change", event="dental", new_place="")
    assert desk.problem("change", event="dental", new_title="Dental check") == "calendar_no_change"
    assert desk.problem("change", event="dental") == "input_invalid"
    assert desk.problem("change", event="dental", new_time="08:00") == "calendar_in_the_past"


def test_days_can_be_named(desk: Desk) -> None:
    desk.load(DENTIST)
    text = desk.preview("change", event="dentist", event_day="today", new_day="friday")
    assert "To: Fri 11 Jan 15:00 to 16:00" in text
    assert "To: Thu 10 Jan 15:00" in desk.preview("change", event="dentist", new_day="tomorrow")
    # Today is a Wednesday, so this is the next one.
    assert "To: Wed 16 Jan 15:00" in desk.preview("change", event="dentist", new_day="wednesday")
    assert "Tue 15 Jan all day" in desk.preview("add", title="Trip", day="tuesday")
    listed = desk.runner.run("calendar_day", {"day": "today"})
    assert isinstance(listed, EventList)
    assert [item.title for item in listed.events] == ["Dentist"]


def test_what_was_shown_is_done_even_after_midnight(desk: Desk) -> None:
    desk.load(event(":20300111T200000Z", ":20300111T210000Z", "Dentist"))
    desk.preview("change", event="dentist", new_day="tomorrow")
    desk.clock.advance(timedelta(hours=16))
    assert "Thu 10 Jan 15:00" in desk.approve("change", event="dentist", new_day="tomorrow")


def test_every_day_name_means_a_day_of_the_coming_week() -> None:
    today = date(2030, 1, 9)
    names = [name for name in DayName if name not in {DayName.TODAY, DayName.TOMORROW}]
    days = [name.after(today) for name in names]
    assert [f"{day:%A}".lower() for day in days] == names
    assert sorted(days) == [today + timedelta(days=number) for number in range(1, 8)]


def test_a_running_event_can_get_longer(desk: Desk) -> None:
    desk.load(event(":20300109T133000Z", ":20300109T143000Z", "Call"))
    desk.do("change", event="call", hours=2)
    assert desk.week() == ["Wed 9 Jan 08:30 to 10:30|Call"]


def test_moving_an_all_day_event(desk: Desk) -> None:
    desk.load(event(";VALUE=DATE:20300110", ";VALUE=DATE:20300112", "Trip"))
    desk.do("change", event="trip", new_day="2030-01-12")
    assert desk.week() == ["Sat 12 Jan to Sun 13 Jan, all day|Trip"]
    assert desk.problem("change", event="trip", new_time="10:00") == "calendar_all_day"


def test_moving_one_time_of_a_repeating_event(desk: Desk) -> None:
    desk.load(STAND_UP)
    move = {"event": "stand-up", "event_day": "2030-01-10", "new_time": "14:00"}
    assert "It repeats, and only this one time changes." in desk.preview("change", **move)
    desk.approve("change", **move)
    assert desk.week() == [
        "Wed 9 Jan 10:00 to 10:30|Stand-up",
        "Thu 10 Jan 14:00 to 14:30|Stand-up",
        "Fri 11 Jan 10:00 to 10:30|Stand-up",
        "Sat 12 Jan 10:00 to 10:30|Stand-up",
    ]
    desk.do("change", **{**move, "new_time": "15:00"})
    assert desk.week()[1] == "Thu 10 Jan 15:00 to 15:30|Stand-up"
    assert desk.provider.text(FIRST).count("BEGIN:VEVENT") == 2


def test_deleting_one_time_or_all_of_a_repeating_event(desk: Desk) -> None:
    desk.load(STAND_UP)
    desk.do("change", event="stand-up", event_day="2030-01-10", new_time="14:00")
    for day in ("2030-01-10", "2030-01-11"):
        text = desk.preview("delete", event="stand-up", event_day=day)
        assert "only this one time is deleted" in text
        desk.approve("delete", event="stand-up", event_day=day)
    assert desk.week() == [
        "Wed 9 Jan 10:00 to 10:30|Stand-up",
        "Sat 12 Jan 10:00 to 10:30|Stand-up",
    ]
    text = desk.preview("delete", event="stand-up", every_repetition=True)
    assert "with all its repetitions, past ones too" in text
    desk.approve("delete", event="stand-up", every_repetition=True)
    assert desk.week() == []
    assert desk.provider.calendars[0].objects == ()


def test_all_day_repetitions(desk: Desk) -> None:
    desk.load(event(";VALUE=DATE:20300109", ";VALUE=DATE:20300110", "Bins", "RRULE:FREQ=DAILY"))
    desk.do("change", event="bins", event_day="2030-01-10", new_title="Paper bins")
    desk.do("delete", event="bins", event_day="2030-01-11")
    assert desk.week()[:3] == [
        "Wed 9 Jan all day|Bins",
        "Thu 10 Jan all day|Paper bins",
        "Sat 12 Jan all day|Bins",
    ]


def test_deleting_an_event(desk: Desk) -> None:
    desk.load(DENTIST)
    assert desk.preview("delete", event="dentist") == (
        "Delete “Dentist” from the calendar Home: Wed 9 Jan 15:00 to 16:00."
        " P.A.G.E cannot bring it back."
    )
    assert desk.approve("delete", event="dentist") == (
        "Deleted “Dentist”: Wed 9 Jan 15:00 to 16:00."
    )
    assert desk.week() == []


def test_an_unclear_name_is_asked_back(desk: Desk) -> None:
    desk.load(
        event(":20300109T200000Z", ":20300109T210000Z", "Gym"),
        event(":20300109T230000Z", ":20300110T000000Z", "Gym"),
        event(":20300111T200000Z", ":20300111T210000Z", "Gym with Ada"),
        event(":20300109T120000Z", ":20300109T130000Z", "Breakfast"),
    )
    with pytest.raises(PageError) as caught:
        desk.runner.run("calendar_delete", {"event": "gym"})
    assert caught.value.code == "calendar_event_unclear"
    assert "Wed 9 Jan 15:00 to 16:00: Gym; Wed 9 Jan 18:00 to 19:00: Gym" in caught.value.message
    assert "18:00" in desk.preview("delete", event="gym", event_time="18:00")
    assert "Fri 11 Jan" in desk.preview("delete", event="the gym with Ada")
    assert desk.problem("delete", event="gym", event_day="2030-01-10") == "calendar_event_unknown"
    # What is over is only meant if its day is given.
    assert desk.problem("delete", event="breakfast") == "calendar_event_unknown"
    assert "07:00" in desk.preview("delete", event="breakfast", event_day="2030-01-09")


def test_an_event_that_changed_meanwhile_is_left_alone(desk: Desk) -> None:
    desk.load(DENTIST)
    move = {"event": "dentist", "new_day": "2030-01-11"}
    desk.preview("change", **move)
    desk.provider.load(DENTIST.replace("20300109", "20300110"))
    assert desk.problem("change", approved=True, **move) == "calendar_changed"
    assert desk.provider.changes == []
    # Now it knows the new time, and shows that.
    assert "From: Thu 10 Jan" in desk.preview("change", **move)
    desk.provider.load()
    assert desk.problem("change", approved=True, **move) == "calendar_changed"
    assert desk.week() == []


def test_only_what_was_shown_is_carried_out(desk: Desk) -> None:
    assert desk.problem("add", approved=True, title="Gym", day="2030-01-10") == (
        "calendar_not_shown"
    )


def test_repeating_an_approved_change_does_it_once(desk: Desk) -> None:
    # The answer of iCloud can get lost, and then the owner presses the button again.
    gym = {"title": "Gym", "day": "2030-01-10", "time": "18:00"}
    move = {"event": "gym", "new_time": "19:00"}
    delete = {"event": "gym"}
    for tool, arguments, left in (
        ("add", gym, ["Thu 10 Jan 18:00 to 19:00|Gym"]),
        ("change", move, ["Thu 10 Jan 19:00 to 20:00|Gym"]),
        ("delete", delete, []),
    ):
        desk.preview(tool, **arguments)
        desk.provider.lost_answer = True
        with pytest.raises(PageError) as caught:
            desk.approve(tool, **arguments)
        assert caught.value.code == "calendar_unsure"
        desk.provider.lost_answer = False
        desk.approve(tool, **arguments)
        desk.approve(tool, **arguments)
        assert desk.week() == left
    assert desk.provider.changes == ["write", "write", "delete"]


def test_events_with_guests_are_left_to_the_phone(desk: Desk) -> None:
    desk.load(
        event(
            ":20300109T200000Z",
            ":20300109T210000Z",
            "Review",
            "ORGANIZER:mailto:owner@example.com",
            "ATTENDEE:mailto:ada@example.com",
        )
    )
    assert desk.problem("change", event="review", new_time="17:00") == "calendar_has_guests"
    assert desk.problem("delete", event="review") == "calendar_has_guests"


def test_which_calendar_is_used(desk: Desk) -> None:
    def shared(name: str, count: int, *, writable: bool) -> RemoteCalendar:
        address = f"https://calendar.example/{name}/"
        items = [RemoteObject(f"{address}{index}.ics", "1", DENTIST) for index in range(count)]
        return RemoteCalendar(name, tuple(items), address=address, writable=writable)

    desk.provider.calendars += [
        shared("Work", 2, writable=True),
        shared("Club", 3, writable=False),
    ]
    desk.sync()
    call = {"title": "Call", "day": "2030-01-10"}
    assert "the calendar Work:" in desk.preview("add", **call)
    assert "the calendar Home:" in desk.preview("add", calendar="home", **call)
    assert desk.problem("add", title="Call", day="2030-01-10", calendar="Club") == (
        "calendar_unknown"
    )
    desk.provider.calendars.pop(1)
    desk.sync()
    desk.provider.calendars[1] = shared("Club", 1, writable=False)
    desk.sync()
    assert desk.problem("delete", event="dentist") == "calendar_read_only"


@pytest.mark.parametrize(
    "text",
    [
        # A change to this repetition and all later ones.
        calendar_text(
            "BEGIN:VEVENT",
            "UID:1",
            "DTSTART:20300101T150000Z",
            "DTEND:20300101T160000Z",
            "RRULE:FREQ=DAILY",
            "SUMMARY:Walk",
            "END:VEVENT",
            "BEGIN:VEVENT",
            "UID:1",
            "RECURRENCE-ID;RANGE=THISANDFUTURE:20300110T150000Z",
            "DTSTART:20300110T160000Z",
            "DTEND:20300110T170000Z",
            "SUMMARY:Walk",
            "END:VEVENT",
        ),
        event(":20300109T200000Z", ":20300109T210000Z", "Walk", "CREATED:nonsense"),
    ],
)
def test_an_unusual_event_is_not_risked(desk: Desk, text: str) -> None:
    desk.load(text)
    desk.preview("change", event="walk", new_time="17:00")
    move = {"event": "walk", "new_time": "17:00"}
    assert desk.problem("change", approved=True, **move) == ("calendar_cannot_change")
    assert desk.provider.changes == []


def test_an_old_copy_is_mentioned(desk: Desk) -> None:
    desk.clock.advance(timedelta(hours=3))
    text = desk.preview("add", title="Gym", day="2030-01-10")
    assert text.endswith("As of Wed 9 Jan 09:00. That may be out of date.")
