"""The world module with an invented forecast and invented headlines."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.modules import Modules, ModuleSource
from page.core.ports import FoundPlace, Headline, WeatherHour
from page.core.registry import Register, Registry
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.world import register

MIDNIGHT = datetime(2030, 1, 1, tzinfo=UTC)


class FakeWorld:
    def __init__(self) -> None:
        self.codes: dict[int, int] = {}
        self.gusts: dict[int, float] = {}
        self.broken: set[str] = set()

    def find_place(self, name: str) -> Sequence[FoundPlace]:
        known = [FoundPlace("Springfield, Ohio", 1, 2), FoundPlace("Springfield, Utah", 3, 4)]
        return known if name == "Springfield" else []

    def weather(self, latitude: float, longitude: float) -> Sequence[WeatherHour]:
        del longitude
        if "weather" in self.broken:
            raise PageError("web_unreachable", "The website cannot be reached.")
        return [
            WeatherHour(
                MIDNIGHT + timedelta(hours=hour),
                latitude + hour % 24 / 2,
                0.5 if hour == 13 else 0,
                self.gusts.get(hour, 10),
                self.codes.get(hour, 1),
            )
            for hour in range(72)
        ]

    def headlines(self, url: str) -> Sequence[Headline]:
        if url in self.broken:
            raise PageError("web_unreachable", "The website cannot be reached.")
        at = MIDNIGHT + timedelta(hours=9)
        return [Headline(f"{url[-9:]} {number}", url, at) for number in range(3)]


class Desk:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.world = FakeWorld()

        def load() -> Register:
            def with_fake(registry: Registry) -> None:
                register(registry, self.world)

            return with_fake

        self.modules = Modules(Settings(data_dir=folder), clock, [ModuleSource("world", load)])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)

    def say(self, sentence: str) -> str:
        try:
            reply = self.instant.answer(sentence)
        except PageError as error:
            return error.message
        assert reply.tool is not None, sentence
        return reply.text

    def run(self, action: str, *, approved: bool = False, **arguments: Any) -> Any:
        return self.runner.run(f"world_{action}", arguments, approved=approved)

    def update(self) -> None:
        JobRunner(self.modules, launch=lambda work: work(), now=lambda: 0).tick()


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    return Desk(tmp_path, clock)


def test_the_weather_where_the_owner_is(desk: Desk) -> None:
    assert "Say where you are" in desk.say("what's the weather")
    assert desk.say("my place is Springfield, Utah") == "Your place is Springfield, Utah now."
    assert desk.say("what's the weather?") == (
        "Now 9 °C, mostly clear.\n"
        "Tuesday: mostly clear, 3 to 14 °C, 0.5 mm of rain\n"
        "Wednesday: mostly clear, 3 to 14 °C\n"
        "Thursday: mostly clear, 3 to 14 °C"
    )
    # A cloud model may ask for the weather, but need not learn where the owner lives.
    assert desk.run("weather").place == ""


def test_the_weather_elsewhere(desk: Desk) -> None:
    assert desk.say("weather in Springfield").startswith("Springfield, Ohio: 7 °C")
    assert "does not know" in desk.say("weather in Atlantis")


def test_warnings_become_signals_once_a_day(desk: Desk, clock: FakeClock) -> None:
    desk.world.codes = {17: 66, 18: 67, 60: 95}
    desk.world.gusts = {12: 90}
    desk.say("my place is Springfield")
    signals = desk.modules.signals()
    assert [(item.key, item.text) for item in signals] == [
        ("world.ice-2030-01-01", "Ice is likely from about 17:00."),
        ("world.gusts-2030-01-01", "Storm gusts are due now."),
    ]
    clock.advance(timedelta(hours=1))
    assert [item.key for item in desk.modules.signals()] == ["world.ice-2030-01-01"]
    [tile] = desk.modules.tiles()
    assert any(row.urgent for row in tile.rows)


def test_an_old_forecast_is_not_passed_off_as_new(desk: Desk, clock: FakeClock) -> None:
    desk.say("my place is Springfield")
    clock.advance(timedelta(days=4))
    assert "no recent forecast" in desk.say("weather")
    assert desk.modules.signals() == []
    desk.world.broken = {"weather"}
    desk.update()
    [tile] = desk.modules.tiles()
    assert "no recent forecast" in tile.rows[0].text
    assert len(tile.rows) == 6


def test_news_takes_turns_and_survives_a_broken_feed(desk: Desk) -> None:
    assert desk.say("news").startswith("No headlines yet")
    desk.world.broken = {"https://www.nasa.gov/feed/", "weather"}
    desk.update()
    news = desk.run("news")
    assert [item.source for item in news.headlines[:3]] == [
        "BBC Science",
        "Hacker News",
        "BBC Science",
    ]
    assert news.headlines[0].when == "3 h"
    assert news.problems == ["NASA: The website cannot be reached."]
    desk.world.broken = {"https://hnrss.org/frontpage"}
    desk.update()
    # What was read before stays.
    assert {item.source for item in desk.run("news").headlines} == {
        "NASA",
        "BBC Science",
        "Hacker News",
    }


def test_feeds_need_approval(desk: Desk) -> None:
    feed: dict[str, Any] = {"url": "https://paper.example/rss", "name": "The Paper"}
    with pytest.raises(ApprovalRequiredError, match=r"https://paper\.example/rss"):
        desk.run("add_feed", **feed)
    for _ in range(2):
        desk.run("add_feed", approved=True, **feed)
    assert [item.name for item in desk.run("feeds").feeds][-1] == "The Paper"
    with pytest.raises(PageError, match="is a feed called"):
        desk.run("add_feed", approved=True, url="https://b.example/", name="the paper")
    for _ in range(2):
        desk.run("remove_feed", approved=True, name="the paper")
    assert len(desk.run("feeds").feeds) == 3


def test_the_briefing(desk: Desk) -> None:
    assert [item.title for item in desk.modules.sections()] == []
    desk.say("my place is Springfield")
    desk.update()
    titles = {item.title: item.lines for item in desk.modules.sections()}
    assert titles["Weather"][0] == "Now 7 °C, mostly clear"
    assert len(titles["News"]) == 3
