"""The calendar module: reads the owner's calendar, and never changes it."""

from importlib.resources import files

from page.core.ports import CalendarProvider
from page.core.registry import Registry
from page.modules.calendar.cli import add_command
from page.modules.calendar.repository import SqliteEvents
from page.modules.calendar.service import CalendarService
from page.modules.calendar.tools import add_tools


def register(registry: Registry, provider: CalendarProvider) -> None:
    """Put the module together. `app` chooses the calendar service."""
    context = registry.context
    service = CalendarService(
        provider,
        SqliteEvents(context.database),
        context.clock,
        context.settings.zone,
        context.notifier,
    )
    folder = files("page.modules.calendar")
    registry.add_migrations(folder / "migrations")
    add_tools(registry, service)
    add_command(registry, service)
    registry.set_panel(folder / "panel.js")
