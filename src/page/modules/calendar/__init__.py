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
    registry.set_topic(
        "the owner's appointments, and when there is free time",
        "calendar appointment appointments meeting meetings event events "
        "schedule free busy day week monday tuesday wednesday thursday friday "
        "saturday sunday add put book plan find fit hours move postpone reschedule shift change "
        "cancel delete dentist doctor gym training dinner trip",
    )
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
