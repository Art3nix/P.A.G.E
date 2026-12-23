"""The reminders module through its tools, sentences and job, with a clock that the tests move."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.modules import Modules, installed
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.reminders.models import HIDDEN, ReminderList, ReminderView


class Reminders:
    def __init__(self, folder: Path, clock: FakeClock, timezone: str = "UTC") -> None:
        self.clock = clock
        settings = Settings(data_dir=folder, timezone=timezone)
        self.modules = Modules(settings, clock, [installed("reminders")])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)
        self._jobs_time = 0.0

    def do(self, action: str, **arguments: object) -> ReminderView:
        result = self.runner.run(f"reminders_{action}", arguments)
        assert isinstance(result, ReminderView)
        return result

    def open(self, **arguments: object) -> list[ReminderView]:
        result = self.runner.run("reminders_list", arguments)
        assert isinstance(result, ReminderList)
        return result.reminders

    def wait(self, **time: float) -> list[str]:
        """Let time pass, run the job once and return the new messages."""
        self.clock.advance(timedelta(**time))
        jobs = JobRunner(self.modules, launch=lambda work: work(), now=lambda: 0)
        jobs.tick()
        new = self.modules.outbox.undelivered("test")
        if new:
            self.modules.outbox.mark_delivered("test", new[-1].id)
        return [notice.text for notice in new]


@pytest.fixture
def reminders(tmp_path: Path, clock: FakeClock) -> Reminders:
    return Reminders(tmp_path, clock)


def test_it_reminds_once_at_the_right_time(reminders: Reminders) -> None:
    reply = reminders.instant.answer("remind me in 20 minutes to call Ada, please")
    assert reply.text == "I will remind you on Tue 2030-01-01 12:20: call Ada, please. (Number 1)"
    assert reminders.wait(minutes=19) == []
    assert reminders.wait(minutes=1) == ["Reminder: call Ada, please"]
    assert reminders.wait(minutes=1) == []
    assert reminders.open()[0].overdue
    assert reminders.instant.answer("reminder 1 is done").text == "Done: call Ada, please."
    assert reminders.open() == []


@pytest.mark.parametrize(
    ("sentence", "due"),
    [
        ("remind me in two hours to eat", "Tue 2030-01-01 14:00"),
        ("remind me to eat in 5 minutes", "Tue 2030-01-01 12:05"),
        ("remind me at 17:30 to eat", "Tue 2030-01-01 17:30"),
        ("remind me at 9:15 to eat", "Wed 2030-01-02 09:15"),
        ("remind me at 6pm to eat", "Tue 2030-01-01 18:00"),
        ("remind me tomorrow at 17:30 to eat", "Wed 2030-01-02 17:30"),
    ],
)
def test_times_that_need_no_model(reminders: Reminders, sentence: str, due: str) -> None:
    assert reminders.instant.answer(sentence).tool == "reminders_add"
    assert (reminders.open()[0].text, reminders.open()[0].due_local_time) == ("eat", due)


@pytest.mark.parametrize(
    "sentence",
    [
        "remind me to call Ada on Friday",
        "remind me to call Ada on Friday at 17:30",
        "remind me at noon to eat",
        "remind me at 5 to eat",
    ],
)
def test_other_times_are_left_to_a_model(reminders: Reminders, sentence: str) -> None:
    assert reminders.instant.answer(sentence).tool is None


def test_things_to_do_without_a_time(reminders: Reminders) -> None:
    assert reminders.instant.answer("add buy tea to my list").text.startswith("On your list")
    reminders.do("add", text="water plants", in_minutes=10)
    assert reminders.instant.answer("what is on my list").text == (
        "2. water plants (Tue 2030-01-01 12:10)\n1. buy tea"
    )
    assert reminders.wait(days=2) == ["Reminder: water plants (due Tue 2030-01-01 12:10)"]


def test_a_daily_one_keeps_its_time_when_the_clocks_change(
    tmp_path: Path, clock: FakeClock
) -> None:
    # In Berlin, clocks go from 02:00 to 03:00 on 2030-03-31.
    clock.current = datetime(2030, 3, 29, 12, tzinfo=UTC)
    reminders = Reminders(tmp_path, clock, "Europe/Berlin")
    reminders.do("add", text="stretch", at="02:30", repeat="daily")
    reminders.do("add", text="run", at="09:00", repeat="daily")
    due = {item.text: item.due_local_time for item in reminders.open()}
    assert due == {"stretch": "Sat 2030-03-30 02:30", "run": "Sat 2030-03-30 09:00"}
    assert len(reminders.wait(days=1)) == 2
    due = {item.text: item.due_local_time for item in reminders.open()}
    # 02:30 does not exist that night, so it comes an hour later, and is back the day after.
    assert due == {"stretch": "Sun 2030-03-31 03:30", "run": "Sun 2030-03-31 09:00"}
    reminders.wait(days=1)
    assert reminders.open()[0].due_local_time == "Mon 2030-04-01 02:30"


def test_weekdays_and_weeks(reminders: Reminders) -> None:
    # 2030-01-04 is a Friday.
    reminders.do("add", text="stand up", at="2030-01-04T09:00", repeat="weekdays")
    reminders.do("add", text="bins", at="2030-01-04T08:00", repeat="weekly")
    reminders.do("add", text="weekend", at="2030-01-05T09:00", repeat="weekdays")
    assert reminders.open()[-1].due_local_time == "Mon 2030-01-07 09:00"
    # Off for a long time: one message each, and then the next time from now on.
    assert len(reminders.wait(days=20)) == 3
    assert {item.text: item.due_local_time for item in reminders.open()} == {
        "stand up": "Tue 2030-01-22 09:00",
        "weekend": "Tue 2030-01-22 09:00",
        "bins": "Fri 2030-01-25 08:00",
    }


def test_doing_a_repeating_one(reminders: Reminders) -> None:
    reminders.do("add", text="pills", at="13:00", repeat="daily")
    early = reminders.do("done", reminder_id=1)
    assert (early.done, early.due_local_time) == (False, "Wed 2030-01-02 13:00")
    # Once more changes nothing, because it is not due today any longer.
    assert reminders.do("done", reminder_id=1) == early
    assert reminders.wait(hours=2) == []
    assert reminders.do("done", reminder_id=1, for_good=True).done
    assert reminders.open() == []


def test_moving(reminders: Reminders) -> None:
    reminders.do("add", text="tea", in_minutes=1)
    assert reminders.wait(minutes=1) == ["Reminder: tea"]
    assert "12:11" in reminders.instant.answer("snooze reminder 1 for 10 minutes").text
    assert reminders.wait(minutes=10) == ["Reminder: tea"]
    reminders.do("add", text="run", at="18:00", repeat="daily")
    assert "19:30" in reminders.instant.answer("move reminder 2 to 19:30").text
    reminders.wait(hours=8)
    assert reminders.open()[-1].due_local_time == "Wed 2030-01-02 18:00"


@pytest.mark.parametrize(
    "arguments",
    [
        {"at": "2029-01-01T10:00"},
        {"at": "today at 9:00"},
        {"at": "25:00"},
        {"at": "2030-02-30T10:00"},
        {"at": "next week"},
        {"at": "10:00", "in_minutes": 5},
        {"in_minutes": 0},
        {"repeat": "daily"},
    ],
)
def test_bad_times_are_refused(reminders: Reminders, arguments: dict[str, object]) -> None:
    with pytest.raises(PageError):
        reminders.do("add", text="tea", **arguments)
    assert reminders.open() == []


def test_a_private_one_shows_its_text_only_in_private(reminders: Reminders) -> None:
    reminders.do("add", text="hush", in_minutes=5, private=True)
    assert reminders.open()[0].text == HIDDEN
    assert reminders.open(private=True)[0].text == "hush"
    assert reminders.modules.sections()[0].lines == ["(private) (12:05)"]


def test_adding_twice_with_the_same_key_adds_once(reminders: Reminders) -> None:
    for _ in range(2):
        reminders.do("add", text="tea", request_key="a")
    assert len(reminders.open()) == 1


def test_deleting_needs_approval(reminders: Reminders) -> None:
    reminders.do("add", text="tea", in_minutes=5)
    with pytest.raises(ApprovalRequiredError) as caught:
        reminders.runner.run("reminders_delete", {"reminder_id": 1})
    assert "“tea” (Tue 2030-01-01 12:05)" in caught.value.message
    for _ in range(2):
        reminders.runner.run("reminders_delete", {"reminder_id": 1}, approved=True)
    assert reminders.open() == []


def test_the_briefing_sections(reminders: Reminders) -> None:
    reminders.do("add", text="late", in_minutes=1)
    reminders.do("add", text="tonight", at="20:00")
    reminders.do("add", text="tomorrow", at="tomorrow 20:00")
    reminders.do("add", text="some day")
    reminders.clock.advance(timedelta(hours=1))
    assert [section.lines for section in reminders.modules.sections()] == [
        ["late (overdue since Tue 2030-01-01 12:01)", "tonight (20:00)"],
        ["some day"],
    ]


def test_the_dashboard_shows_what_can_be_done_now(reminders: Reminders) -> None:
    reminders.do("add", text="buy tea")
    reminders.do("add", text="call Ada", in_minutes=30)
    reminders.do("add", text="secret", private=True)
    reminders.do("add", text="much later", in_hours=48)
    [tile] = reminders.modules.tiles()
    shown = [(row.text, row.value) for row in tile.rows]
    assert shown == [("call Ada", "12:30"), ("buy tea", ""), ("(private)", "")]
    button = tile.rows[0].button
    assert button is not None
    reminders.runner.run(button.tool, button.input)
    [tile] = reminders.modules.tiles()
    assert len(tile.rows) == 2
