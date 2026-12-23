"""Speaking first, with an invented module that notices things."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeClock, source

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.modules import Modules, installed
from page.core.registry import Registry, Signal
from page.core.runner import ToolRunner
from page.modules.initiative.service import MOST_A_DAY


class Desk:
    def __init__(self, folder: Path) -> None:
        # 15:00 in New York.
        self.clock = FakeClock(datetime(2030, 1, 1, 20, tzinfo=UTC))
        self.noticed: list[Signal] = []
        self.urgent: list[bool] = []

        def sensor(registry: Registry) -> None:
            registry.add_signals(lambda: self.noticed)

        def broken(registry: Registry) -> None:
            registry.add_signals(lambda: [Signal("x", str(1 // 0))])

        self.modules = Modules(
            Settings(data_dir=folder, timezone="America/New_York"),
            self.clock,
            [source("broken", broken), source("sensor", sensor), installed("initiative")],
        )
        self.modules.migrate()
        self.instant = InstantRoute(self.modules, ToolRunner(self.modules))

    def say(self, sentence: str) -> str:
        reply = self.instant.answer(sentence)
        assert reply.tool is not None, sentence
        return reply.text

    def hears(self, **later: float) -> list[str]:
        """What the owner gets after some time."""
        self.clock.advance(timedelta(**later))
        JobRunner(self.modules, launch=lambda work: work(), now=lambda: 0).tick()
        new = self.modules.outbox.undelivered("test")
        if new:
            self.modules.outbox.mark_delivered("test", new[-1].id)
        self.urgent = [notice.urgent for notice in new]
        return [notice.text for notice in new]


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def test_news_is_told_once_and_together(desk: Desk) -> None:
    assert desk.hears() == []
    desk.noticed = [Signal("a", "Ice."), Signal("b", "Storm.")]
    assert desk.hears() == ["Ice.\nStorm."]
    assert desk.hears(minutes=1) == []
    desk.noticed.append(Signal("c", "Fog."))
    assert desk.hears(minutes=1) == ["Fog."]


def test_at_night_only_what_is_urgent(desk: Desk) -> None:
    desk.noticed = [Signal("a", "Ice."), Signal("b", "Fire!", urgent=True)]
    assert desk.hears(hours=8) == ["Fire!"]
    assert desk.urgent == [True]
    assert desk.hears(hours=8) == []
    # 07:30 in the morning.
    assert desk.hears(minutes=30) == ["Ice."]
    assert desk.urgent == [False]


def test_what_is_no_longer_true_in_the_morning_is_not_said(desk: Desk) -> None:
    desk.noticed = [Signal("a", "Ice.")]
    assert desk.hears(hours=8) == []
    desk.noticed = []
    assert desk.hears(hours=10) == []


def test_asking_for_quiet(desk: Desk) -> None:
    text = "I will not speak first until Tue 17:00, unless it is urgent."
    assert desk.say("leave me alone for 2 hours") == text
    desk.noticed = [Signal("a", "Ice.")]
    assert desk.hears(minutes=119) == []
    assert desk.hears(minutes=1) == ["Ice."]
    desk.say("do not disturb for 45 minutes")
    desk.noticed = [Signal("b", "Storm.")]
    assert desk.hears() == []
    assert "Quiet hours: 22:00 to 07:30." in desk.say("I'm back")
    assert desk.hears() == ["Storm."]
    with pytest.raises(PageError, match="less than or equal"):
        desk.instant.answer("leave me alone for 1000 hours")


def test_other_quiet_hours(desk: Desk) -> None:
    desk.say("quiet hours from 14:00 to 16:00")
    desk.noticed = [Signal("a", "Ice.")]
    assert desk.hears() == []
    assert desk.hears(hours=1) == ["Ice."]
    assert "never" in desk.say("quiet hours from 1:00 to 1:00")
    desk.noticed = [Signal("b", "Storm.")]
    assert desk.hears(hours=9) == ["Storm."]


def test_there_is_a_limit_for_one_day(desk: Desk) -> None:
    desk.say("quiet hours from 1:00 to 1:00")
    heard: list[str] = []
    for number in range(MOST_A_DAY + 3):
        desk.noticed = [Signal(str(number), f"News {number}.")]
        heard += desk.hears(minutes=1)
    assert len(heard) == MOST_A_DAY
    desk.noticed.append(Signal("fire", "Fire!", urgent=True))
    assert desk.hears() == ["Fire!"]
    assert desk.hears(days=1) == [f"News {MOST_A_DAY + 2}."]
