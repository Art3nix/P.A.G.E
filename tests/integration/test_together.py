"""All modules of P.A.G.E together, where one uses what others offer."""

from datetime import timedelta
from pathlib import Path

from fakes import FakeClock, FakeModel

from page.app import MODULES
from page.core.config import Settings
from page.core.instant import InstantRoute
from page.core.modules import Modules
from page.core.provider import Message, Role
from page.core.runner import ToolRunner


def test_every_step_of_the_first_protocols_is_understood(tmp_path: Path, clock: FakeClock) -> None:
    modules = Modules(Settings(data_dir=tmp_path), clock, MODULES)
    modules.migrate()
    runner = ToolRunner(modules)
    route = InstantRoute(modules, runner)
    found = runner.run("protocols_list", {})
    for protocol in found.model_dump()["protocols"]:
        assert route.tool_for(protocol["name"]) == "protocols_run"
        for step in protocol["steps"]:
            assert route.tool_for(step) not in {None, "protocols_run"}, step


def test_a_schedule_starts_an_agent_and_reacts_to_its_draft(
    tmp_path: Path, clock: FakeClock
) -> None:
    model = FakeModel("stand-in", Message(Role.MODEL, "# Prices\n\nThey rise."))
    modules = Modules(Settings(data_dir=tmp_path), clock, MODULES, model)
    modules.migrate()
    runner = ToolRunner(modules)
    InstantRoute(modules, runner)
    runner.run("projects_create", {"name": "Tea shop", "goal": "Sell tea."})
    task = "let the analyst work in tea shop on prices"
    runner.run("schedules_add", {"do": task, "at": "13:00", "every": "tuesday"})
    runner.run("schedules_add_trigger", {"do": "say Time to read", "event": "projects.draft"})
    jobs = {name: job for item in modules.active for name, job in item.jobs.items()}
    clock.advance(timedelta(hours=1))
    # The order in which they would come round. The world job would need the internet.
    for name in ("schedules_run", "projects_work", "schedules_run", "initiative_look"):
        jobs[name].run()
    assert [notice.text for notice in modules.outbox.undelivered("test")] == [
        "The analyst starts on it in Tea shop, as task 1.",
        "The analyst finished a draft in Tea shop: Prices.md",
        "The analyst finished Prices.md in Tea shop.\n\nTime to read.",
    ]


def test_every_event_belongs_to_a_module(tmp_path: Path, clock: FakeClock) -> None:
    modules = Modules(Settings(data_dir=tmp_path), clock, MODULES)
    modules.migrate()
    assert set(modules.events()) == {
        "calendar.soon",
        "machine.done",
        "machine.stuck",
        "mail.new",
        "projects.draft",
        "projects.goal",
        "world.weather",
    }
