"""What modules do without being asked: regular jobs, notices and briefing sections."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeClock, sample_source, source

from page.core.config import Settings
from page.core.jobs import JobRunner
from page.core.modules import Modules, ModuleSource
from page.core.registry import Guidance, Job, Registry, Section
from page.core.runner import ToolRunner


def load(folder: Path, clock: FakeClock, *sources: ModuleSource) -> Modules:
    modules = Modules(Settings(data_dir=folder), clock, sources)
    modules.migrate()
    return modules


def test_notices_reach_every_channel_once(tmp_path: Path, clock: FakeClock) -> None:
    outbox = load(tmp_path, clock).outbox
    notifier = outbox.for_module("sample")
    for _ in range(2):
        notifier.send("Tea is ready", "tea")
    outbox.for_module("other").send("Tea is cold", "tea", urgent=True)
    first, second = outbox.undelivered("web")
    assert (first.module, first.text, second.text) == ("sample", "Tea is ready", "Tea is cold")
    assert (first.urgent, second.urgent) == (False, True)

    outbox.mark_delivered("web", first.id)
    outbox.mark_delivered("web", first.id - 1)
    assert outbox.undelivered("web") == [second]
    assert len(outbox.undelivered("another")) == 2
    clock.advance(timedelta(days=2))
    assert outbox.undelivered("web") == [second]
    assert outbox.undelivered("new") == []


def test_a_job_of_a_module_sends_a_notice(tmp_path: Path, clock: FakeClock) -> None:
    modules = load(tmp_path, clock, sample_source())
    ToolRunner(modules).run("greeting_add", {"name": "Ada"})
    jobs = JobRunner(modules, launch=lambda work: work(), now=lambda: 0)
    jobs.tick()
    assert [notice.text for notice in modules.outbox.undelivered("web")] == ["Hello, Ada"]


def test_jobs_keep_to_their_times_and_never_overlap(tmp_path: Path, clock: FakeClock) -> None:
    ran: list[str] = []

    def crash() -> None:
        ran.append("crash")
        raise RuntimeError

    def register(registry: Registry) -> None:
        registry.add_job(Job("crash", crash, timedelta(seconds=10)))
        registry.add_job(Job("slow", lambda: ran.append("slow"), timedelta(seconds=30)))

    launched: list[Callable[[], None]] = []
    now = [0.0]
    jobs = JobRunner(
        load(tmp_path, clock, source("work", register)), launched.append, lambda: now[0]
    )

    def tick(at: float) -> list[str]:
        """Return what ran, and leave the work unfinished."""
        now[0] = at
        jobs.tick()
        ran.clear()
        waiting = [*launched]
        launched.clear()
        for work in waiting:
            work()
        return [*ran]

    assert tick(0) == ["crash", "slow"]
    assert tick(9) == []
    assert tick(10) == ["crash"]
    now[0] = 40
    jobs.tick()
    jobs.tick()
    now[0] = 80
    jobs.tick()
    assert len(launched) == 2


def test_one_broken_module_does_not_spoil_the_briefing(tmp_path: Path, clock: FakeClock) -> None:
    def fail() -> list[str]:
        raise RuntimeError("private text")

    def broken(registry: Registry) -> None:
        registry.add_section("Broken", fail)
        registry.add_guidance(lambda: Guidance("x" if fail() else "y"))

    def fine(registry: Registry) -> None:
        registry.add_section("Fine", lambda: ["one"])
        registry.add_section("Empty", list)
        registry.add_guidance(lambda: None)
        registry.add_guidance(lambda: Guidance("Be kind."))

    modules = load(tmp_path, clock, source("broken", broken), source("fine", fine))
    assert modules.sections() == [
        Section("Broken", ["broken could not be read."]),
        Section("Fine", ["one"]),
    ]
    assert modules.guidance() == [Guidance("Be kind.", module="fine")]


@pytest.mark.parametrize("name", ["core_notices", "core_cursors"])
def test_modules_cannot_write_notices_directly(tmp_path: Path, clock: FakeClock, name: str) -> None:
    database = load(tmp_path, clock).database.for_module("sample")
    with pytest.raises(Exception, match=r"prohibited|authorized"), database.read() as connection:
        connection.execute(f"SELECT * FROM {name}").fetchall()  # noqa: S608
