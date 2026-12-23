"""The machine module with an invented computer and an invented calculation."""

from argparse import ArgumentParser
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.modules import Modules, ModuleSource
from page.core.ports import FileEnd, GraphicsCard, Vitals
from page.core.registry import Register, Registry
from page.core.runner import ToolRunner
from page.modules.machine import register

WELL = Vitals(0.1, 0.5, 0.4, 120_000_000_000, timedelta(hours=30))


class FakeMachine:
    def __init__(self) -> None:
        self.now = WELL
        self.files: dict[str, FileEnd] = {}

    def vitals(self) -> Vitals:
        return self.now

    def file_end(self, path: str) -> FileEnd | None:
        return self.files.get(path)


class Desk:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.clock = clock
        self.machine = FakeMachine()

        def load() -> Register:
            def with_fake(registry: Registry) -> None:
                register(registry, self.machine)

            return with_fake

        self.modules = Modules(Settings(data_dir=folder), clock, [ModuleSource("machine", load)])
        self.modules.migrate()
        self.instant = InstantRoute(self.modules, ToolRunner(self.modules))
        self.parser = ArgumentParser()
        self.modules.command("machine").configure(self.parser)
        self.log("start")

    def say(self, sentence: str) -> str:
        reply = self.instant.answer(sentence)
        assert reply.tool is not None, sentence
        return reply.text

    def page(self, *words: str) -> str:
        return self.modules.command("machine").run(self.parser.parse_args(words))

    def watch(self, *more: str) -> str:
        return self.page(
            "watch", "Bridge", "--file", "/logs/bridge", "--pattern", r"^step (\d+)",
            "--total", "100", *more,
        )  # fmt: skip

    def log(self, text: str, **later: float) -> None:
        """The calculation writes something, after some time."""
        self.clock.advance(timedelta(**later) or timedelta(seconds=1))
        self.machine.files["/logs/bridge"] = FileEnd(text, self.clock.now())
        JobRunner(self.modules, launch=lambda work: work(), now=lambda: 0).tick()

    def signals(self) -> list[str]:
        return [signal.text for signal in self.modules.signals()]


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    return Desk(tmp_path, clock)


def test_the_status(desk: Desk) -> None:
    assert desk.say("system status") == (
        "Processor: 10%\nMemory: 50%\nDisk: 40%, 120 GB free\nRunning for: 1 d 6 h"
    )
    assert desk.signals() == []


def test_problems_are_noticed_once_a_day(desk: Desk) -> None:
    card = GraphicsCard("Card", 0.99, 0.5, 91)
    desk.machine.now = replace(
        WELL, disk=0.95, disk_free=9_000_000_000, cards=(card,), battery=0.1, plugged_in=False
    )
    assert desk.signals() == [
        "The disk is nearly full: 9.0 GB are left.",
        "The battery is at 10% and not charging.",
        "The graphics card is at 91 °C.",
    ]
    assert len({signal.key for signal in desk.modules.signals()}) == 3
    [tile] = desk.modules.tiles()
    assert [row.text for row in tile.rows if row.urgent] == ["Disk", "Card", "Battery"]
    desk.machine.now = replace(WELL, battery=0.1)
    assert desk.signals() == []


def test_following_a_job(desk: Desk) -> None:
    assert desk.watch() == "Bridge: no progress in the log yet."
    desk.log("step 10\nstep 20\nthinking")
    assert desk.say("how are my jobs") == "Bridge: at 20%."
    desk.log("step 40", minutes=10)
    assert desk.say("how are my jobs") == "Bridge: at 40%, about 30 min left."
    assert desk.signals() == []
    desk.log("step 100", minutes=30)
    assert desk.say("how are my jobs") == "Bridge: finished at 12:40."
    assert desk.signals() == ["Bridge has finished."]
    desk.clock.advance(timedelta(days=2))
    assert desk.signals() == []
    assert desk.say("how are my jobs") == "I am not following any job."


def test_a_job_that_goes_quiet_and_comes_back(desk: Desk) -> None:
    desk.watch()
    desk.log("step 10")
    desk.clock.advance(timedelta(minutes=50))
    [signal] = desk.modules.signals()
    assert signal.text == "Bridge may be stuck: at 10%, nothing new for 50 min"
    desk.log("step 11")
    assert desk.signals() == []


def test_a_job_that_starts_again(desk: Desk) -> None:
    desk.watch()
    desk.log("step 100")
    desk.log("step 5", hours=1)
    assert desk.say("how are my jobs") == "Bridge: at 5%."
    desk.log("step 10", minutes=10)
    assert desk.say("how are my jobs") == "Bridge: at 10%, about 3 h left."


def test_a_text_can_mark_the_end(desk: Desk) -> None:
    desk.watch("--done", "converged")
    desk.log("step 60\nconverged")
    assert "finished" in desk.say("how are my jobs")


def test_the_command_explains_mistakes(desk: Desk) -> None:
    desk.watch()
    cases: list[tuple[Callable[[], str], str]] = [
        (desk.watch, "already a job"),
        (lambda: desk.page("unwatch", "Tower"), "no job"),
        (
            lambda: desk.page("watch", "a", "--file", "x", "--pattern", r"\d+", "--total", "1"),
            "brackets",
        ),
        (
            lambda: desk.page("watch", "a", "--file", "x", "--pattern", "(", "--total", "1"),
            "not a regular",
        ),
        (
            lambda: desk.page("watch", "a", "--file", "/no", "--pattern", "(a)", "--total", "1"),
            "cannot be read",
        ),
    ]
    for call, reason in cases:
        with pytest.raises(PageError, match=reason):
            call()
    assert "Bridge" in desk.page("jobs")
    desk.page("unwatch", "bridge")
    assert desk.page("jobs") == "I am not following any job."


def test_a_backup(desk: Desk, tmp_path: Path) -> None:
    assert desk.say("make a backup").startswith("Done. The backup is called ")
    assert len(list((tmp_path / "backups").iterdir())) == 1
