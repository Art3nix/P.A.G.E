"""The calendar module: reads the owner's calendar, and changes it after an approval."""

from importlib.resources import files

from page.core.ports import CalendarProvider
from page.core.registry import Registry
from page.modules.calendar.changes import CalendarEditor
from page.modules.calendar.cli import add_command
from page.modules.calendar.repository import SqliteEvents
from page.modules.calendar.service import CalendarService
from page.modules.calendar.tools import add_tools


def register(registry: Registry, provider: CalendarProvider) -> None:
    """Put the module together. `app` chooses the calendar service."""
    registry.set_topic(
        "see, add, move and cancel the owner's appointments, and find free time",
        "calendar appointment appointments meeting meetings event events "
        "schedule free busy day week monday tuesday wednesday thursday friday "
        "saturday sunday add put book plan find fit hours move postpone reschedule shift change "
        "push delay back later earlier long longer shorter rename cancel delete dentist doctor "
        "haircut gym training breakfast lunch dinner party trip",
    )
    context = registry.context
    events, clock, zone = SqliteEvents(context.database), context.clock, context.settings.zone
    service = CalendarService(provider, events, clock, zone, context.notifier)
    editor = CalendarEditor(service, provider, events, clock, zone)
    folder = files("page.modules.calendar")
    registry.add_migrations(folder / "migrations")
    add_tools(registry, service, editor)
    add_command(registry, service)
    registry.set_panel(folder / "panel.js")
