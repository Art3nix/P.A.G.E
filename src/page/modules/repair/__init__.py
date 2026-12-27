"""The repair module: notes what fails and what is missing, and has an agent draft a fix."""

from datetime import timedelta
from importlib.resources import files

from page.core.ports import OwnCode
from page.core.registry import Job, Registry
from page.modules.repair.cli import add_command
from page.modules.repair.repository import SqliteIssues
from page.modules.repair.service import RepairService
from page.modules.repair.tools import add_tools
from page.modules.repair.worker import RepairWorker


def register(registry: Registry, code: OwnCode) -> None:
    context = registry.context
    issues = SqliteIssues(context.database)
    service = RepairService(
        issues, context.clock, context.failures, can_draft=context.model is not None
    )
    worker = RepairWorker(issues, code, context.model, context.clock, context.notifier)
    folder = files("page.modules.repair")

    def look() -> None:
        service.collect()
        service.choose()

    registry.set_topic(
        "P.A.G.E's own failures, missing abilities and drafted fixes",
        "issue issues bug bugs broken wrong failure failures error fix repair wish missing ability"
        " improve yourself draft patch",
    )
    registry.add_migrations(folder / "migrations")
    add_tools(registry, service)
    add_command(registry, service)
    registry.add_job(Job("repair_look", look, timedelta(seconds=30)))
    registry.add_job(Job("repair_work", worker.work, timedelta(seconds=15)))
    registry.add_refusal(service.note_refusal)
    registry.add_recall(service.collect_quietly)
    registry.add_section("Repairs", service.briefing)
    registry.add_tile(service.tile)
    registry.add_waiting(service.waiting)
    registry.set_panel(folder / "panel.js")
