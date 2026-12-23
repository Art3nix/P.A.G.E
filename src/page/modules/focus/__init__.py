"""The focus module: a timer for one task at a time, and what was worked on today."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.focus.repository import SqliteSessions
from page.modules.focus.service import FocusService
from page.modules.focus.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "a timer for working on one task",
        "focus timer concentrate work session sessions pause break pomodoro minutes",
    )
    context = registry.context
    service = FocusService(SqliteSessions(context.database), context.clock, context.settings.zone)
    folder = files("page.modules.focus")
    registry.add_migrations(folder / "migrations")
    add_tools(registry, service)
    registry.add_tile(service.tile)
    registry.set_panel(folder / "panel.js")
