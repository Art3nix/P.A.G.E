"""The briefing with two invented modules that add to it."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeClock, source

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.modules import Modules, installed
from page.core.registry import Registry
from page.core.runner import ToolRunner


class Briefings:
    def __init__(self, folder: Path, clock: FakeClock, timezone: str = "UTC") -> None:
        self.clock = clock
        self.tasks = ["water plants"]

        def tasks(registry: Registry) -> None:
            registry.add_section("To do", lambda: self.tasks)

        def broken(registry: Registry) -> None:
            registry.add_section("Broken", lambda: [str(1 // 0)])

        self.modules = Modules(
            Settings(data_dir=folder, timezone=timezone),
            clock,
            [source("tasks", tasks), source("broken", broken), installed("briefing")],
        )
        self.modules.migrate()
        self.instant = InstantRoute(self.modules, ToolRunner(self.modules))

    def say(self, sentence: str) -> str:
        reply = self.instant.answer(sentence)
        assert reply.tool is not None
        return reply.text

    def wait(self, **time: float) -> list[str]:
        self.clock.advance(timedelta(**time))
        JobRunner(self.modules, launch=lambda work: work(), now=lambda: 0).tick()
        new = self.modules.outbox.undelivered("test")
        if new:
            self.modules.outbox.mark_delivered("test", new[-1].id)
        return [notice.text for notice in new]


@pytest.fixture
def briefings(tmp_path: Path, clock: FakeClock) -> Briefings:
    return Briefings(tmp_path, clock)


def test_it_puts_the_parts_together(briefings: Briefings) -> None:
    assert briefings.say("what should I do today?") == (
        "Tuesday 2030-01-01\n\nTo do\n- water plants\n\nBroken\n- broken could not be read."
    )
    briefings.modules.switch("broken", on=False)
    briefings.tasks = []
    assert briefings.say("brief me") == (
        "Tuesday 2030-01-01\nNothing is planned, and nothing is waiting."
    )
    assert briefings.modules.tool("briefing_now").private


def test_it_comes_once_a_day(briefings: Briefings) -> None:
    assert briefings.say("brief me every day at 7:30") == "I will brief you every day at 07:30."
    # It is noon, so today's has passed.
    assert briefings.wait(minutes=1) == []
    assert briefings.wait(hours=19) == []
    assert len(briefings.wait(minutes=30)) == 1
    assert briefings.wait(minutes=1) == []
    assert len(briefings.wait(days=1)) == 1
    briefings.say("stop the daily briefing")
    assert briefings.wait(days=1) == []


def test_a_late_one_is_sent_only_while_it_is_useful(briefings: Briefings) -> None:
    briefings.say("brief me daily at 13:00")
    assert len(briefings.wait(hours=4)) == 1
    assert briefings.wait(hours=26) == []
    assert len(briefings.wait(hours=19.5)) == 1


def test_the_time_is_local_all_year(tmp_path: Path, clock: FakeClock) -> None:
    clock.current = datetime(2030, 3, 30, 4, tzinfo=UTC)
    briefings = Briefings(tmp_path, clock, "Europe/Berlin")
    briefings.say("brief me every morning at 07:00")
    assert briefings.wait(hours=1, minutes=59) == []
    assert len(briefings.wait(minutes=1)) == 1
    # Summer time starts that night, so seven o'clock is an hour earlier in UTC.
    assert briefings.wait(hours=22, minutes=59) == []
    assert len(briefings.wait(minutes=1)) == 1


def test_a_bad_time_is_refused(briefings: Briefings) -> None:
    with pytest.raises(PageError):
        briefings.instant.answer("brief me every day at 27:00")
