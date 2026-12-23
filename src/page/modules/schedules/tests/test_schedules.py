"""Schedules on top of invented modules."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeClock, source
from pydantic import BaseModel, ConfigDict

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.modules import Modules, installed
from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Signal, Tool
from page.core.runner import ApprovalRequiredError, ToolRunner


class Lamp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room: str = ""
    request_key: str | None = None
    private: bool = False


class Desk:
    def __init__(self, folder: Path, clock: FakeClock, timezone: str = "UTC") -> None:
        self.clock = clock
        self.lamps: list[Lamp] = []
        self.signals: list[Signal] = []

        def light(request: Lamp) -> Lamp:
            if request.room == "cellar":
                raise PageError("dark", "There is no lamp.")
            self.lamps.append(request)
            return request

        def lamp(registry: Registry) -> None:
            registry.add_tool(Tool("lamp_on", "Light.", Access.ADD, Lamp, light))
            registry.add_phrase(
                Phrase[Lamp](
                    "lamp_on",
                    ("light the {room}",),
                    lambda done: f"Light in the {done.room}.",
                    "light the kitchen",
                    {"room": Text()},
                )
            )
            registry.add_signals(lambda: self.signals, {"bell": "somebody rings"})

        self.modules = Modules(
            Settings(data_dir=folder, timezone=timezone),
            clock,
            [source("lamp", lamp), installed("protocols"), installed("schedules")],
        )
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def run(self, tool: str, **arguments: object) -> dict[str, Any]:
        return self.runner.run(f"schedules_{tool}", arguments).model_dump()

    def say(self, sentence: str) -> str:
        reply = self.instant.answer(sentence)
        assert reply.tool is not None
        return reply.text

    def tick(self, **time: float) -> list[str]:
        self.clock.advance(timedelta(**time))
        JobRunner(self.modules, launch=lambda work: work(), now=lambda: 0).tick()
        new = self.modules.outbox.undelivered("test")
        if new:
            self.modules.outbox.mark_delivered("test", new[-1].id)
        return [notice.text for notice in new]


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    return Desk(tmp_path, clock)  # It is Tuesday, 2030-01-01, 12:00.


def test_a_sentence_runs_every_day(desk: Desk) -> None:
    assert desk.say("every day at 13:00 do light the kitchen") == (
        "I will do “light the kitchen” every day at 13:00."
        " The next time is Tue 2030-01-01 13:00. (Number 1)"
    )
    assert desk.tick(minutes=59) == []
    assert desk.tick(minutes=1) == ["Light in the kitchen."]
    assert desk.tick(minutes=1) == []
    assert desk.tick(days=1) == ["Light in the kitchen."]
    assert len(desk.lamps) == 2
    assert desk.lamps[0].request_key != desk.lamps[1].request_key


def test_a_protocol_runs_by_its_name(desk: Desk) -> None:
    desk.say("new protocol evening: light the kitchen; light the hall")
    desk.say("run evening every weekend at 9:00")
    assert desk.run("list")["schedules"][0]["next_local_time"] == "Sat 2030-01-05 09:00"
    assert desk.tick(days=3, hours=21) == ["Light in the kitchen.\n\nLight in the hall."]


@pytest.mark.parametrize(
    ("every", "following"),
    [
        ("once", "Wed 2030-01-02"),
        ("day", "Wed 2030-01-02"),
        ("weekday", "Wed 2030-01-02"),
        ("weekend", "Sat 2030-01-05"),
        ("tuesday", "Tue 2030-01-08"),
        ("monday", "Mon 2030-01-07"),
    ],
)
def test_the_next_time(desk: Desk, every: str, following: str) -> None:
    view = desk.run("add", do="light the hall", at="12:00", every=every)
    assert view["next_local_time"] == f"{following} 12:00"


def test_once_is_once(desk: Desk) -> None:
    desk.run("add", do="light the hall", at="13:00", every="once")
    assert desk.tick(hours=1) == ["Light in the hall."]
    assert desk.tick(days=1) == []
    assert desk.run("list")["schedules"][0]["next_local_time"] is None


def test_it_stays_at_the_same_local_time_when_the_clocks_change(tmp_path: Path) -> None:
    clock = FakeClock(datetime(2030, 3, 9, 12, tzinfo=UTC))
    desk = Desk(tmp_path, clock, "America/New_York")
    # Clocks go forward on 2030-03-10, from 2:00 to 3:00.
    desk.run("add", do="light the hall", at="02:30")
    desk.run("add", do="light the kitchen", at="09:00")
    assert desk.tick(hours=1) == []
    assert desk.tick(hours=1, minutes=1) == ["Light in the kitchen."]  # 9:01 is 14:01 in UTC.
    views = desk.run("list")["schedules"]
    assert [view["next_local_time"] for view in views] == [
        "Sun 2030-03-10 03:30",
        "Sun 2030-03-10 09:00",
    ]
    clock.current = datetime(2030, 3, 10, 13, 0, tzinfo=UTC)
    assert "Light in the kitchen." in desk.tick()


def test_a_time_that_was_missed_by_far_is_skipped(desk: Desk) -> None:
    desk.run("add", do="light the hall", at="13:00")
    assert desk.tick(hours=4) == ["Light in the hall."]
    assert desk.tick(hours=26) == []
    assert desk.run("list")["schedules"][0]["next_local_time"] == "Thu 2030-01-03 13:00"


def test_it_waits_for_an_event(desk: Desk) -> None:
    desk.signals = [Signal("old", "Ada rings.", event="bell")]
    events = desk.run("events")["events"]
    assert events == [{"event": "lamp.bell", "happens": "somebody rings"}]
    view = desk.run("add_trigger", do="light the hall", event="lamp.bell", about="ada")
    assert view["when"] == "when this happens: somebody rings (only “ada”)"
    assert desk.tick() == []  # It rang before the schedule was there.
    desk.signals.append(Signal("bo", "Bo rings.", event="bell"))
    desk.signals.append(Signal("other", "Ada sings."))
    assert desk.tick() == []
    desk.signals.append(Signal("new", "Ada rings again.", event="bell"))
    assert desk.tick() == ["Ada rings again.\n\nLight in the hall."]
    assert desk.tick(days=61) == []
    assert desk.tick() == []


def test_a_pause(desk: Desk) -> None:
    desk.run("add", do="light the hall", at="13:00")
    desk.run("add_trigger", do="light the kitchen", event="lamp.bell")
    assert desk.say("pause schedule 1").startswith("Paused: “light the hall”")
    desk.say("pause schedule 2")
    desk.signals = [Signal("a", "Ring.", event="bell")]
    assert desk.tick(days=2) == []
    desk.say("resume schedule 1")
    desk.say("resume schedule 2")
    assert desk.tick() == []  # What was missed during the pause is over.
    assert desk.tick(hours=1) == ["Light in the hall."]


def test_what_goes_wrong_is_said(desk: Desk) -> None:
    desk.run("add", do="light the cellar", at="13:00")
    assert desk.tick(hours=1) == [
        "“light the cellar” was due, but it did not work: There is no lamp."
    ]
    desk.modules.switch("lamp", on=False)
    [text] = desk.tick(days=1)
    assert "I don't understand it now" in text


@pytest.mark.parametrize(
    ("sentence", "code"),
    [
        ("do my taxes", "schedule_sentence_unknown"),
        ("every day at 7:00 do light the hall", "schedule_nested"),
    ],
)
def test_only_sentences_that_work_are_taken(desk: Desk, sentence: str, code: str) -> None:
    with pytest.raises(PageError) as caught:
        desk.run("add", do=sentence, at="13:00")
    assert caught.value.code == code


def test_an_unknown_event_is_refused(desk: Desk) -> None:
    with pytest.raises(PageError, match=r"I know: lamp\.bell"):
        desk.run("add_trigger", do="light the hall", event="moon")


def test_the_same_schedule_is_added_once(desk: Desk) -> None:
    for _ in range(2):
        assert desk.run("add", do="light the hall", at="13:00")["id"] == 1
    assert len(desk.run("list")["schedules"]) == 1


def test_a_private_one_is_hidden(desk: Desk) -> None:
    desk.run("add", do="light the hall", at="13:00", private=True)
    assert desk.run("list")["schedules"][0]["does"] == "(private)"
    assert desk.run("list", private=True)["schedules"][0]["does"] == "light the hall"
    assert [tile.rows[0].text for tile in desk.modules.tiles()] == ["(private)"]
    desk.tick(hours=1)
    assert desk.lamps[0].private


def test_deleting_needs_approval(desk: Desk) -> None:
    desk.run("add", do="light the hall", at="13:00")
    with pytest.raises(ApprovalRequiredError, match="light the hall”, every day at 13:00"):
        desk.run("delete", schedule_id=1)
    desk.runner.run("schedules_delete", {"schedule_id": 1}, approved=True)
    assert desk.run("list")["schedules"] == []
    assert desk.say("show my schedules").startswith("I do nothing by myself yet")
