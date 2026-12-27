"""The projects module: projects with their files, and agents that work inside one project."""

from datetime import timedelta
from importlib.resources import files

from page.core.ports import WebReader
from page.core.registry import Job, Registry
from page.modules.projects.cli import add_command
from page.modules.projects.repository import SqliteProjects
from page.modules.projects.service import ProjectService
from page.modules.projects.tools import add_tools
from page.modules.projects.worker import AgentWorker


def register(registry: Registry, web: WebReader | None = None) -> None:
    """Put the module together. Without `web`, agents know only the project's files."""
    registry.set_topic(
        "projects with files, and agents that research, plan and write",
        "project projects agent agents research investigate analyse analyze "
        "report document draft plan business file files write review role "
        "compare find team goal playbook playbooks",
    )
    context = registry.context
    store = SqliteProjects(context.database)
    service = ProjectService(store, context.clock, can_delegate=context.model is not None)
    worker = AgentWorker(
        store, context.model, context.clock, context.settings.zone, context.notifier, web
    )
    folder = files("page.modules.projects")
    registry.add_migrations(folder / "migrations")
    add_tools(registry, service)
    add_command(registry, service)
    registry.add_job(Job("projects_work", worker.work, timedelta(seconds=5)))
    registry.add_section("Projects", service.briefing)
    registry.add_signals(
        service.signals,
        {"draft": "an agent has finished a draft", "goal": "a team of agents is done with a goal"},
    )
    registry.add_tile(service.tile)
    registry.add_waiting(service.waiting)
    registry.set_panel(folder / "panel.js")
