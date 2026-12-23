"""The schedules module: things that P.A.G.E does by itself, at a time or when something happens."""

from datetime import timedelta
from importlib.resources import files

from page.core.registry import Job, Registry
from page.modules.schedules.repository import SqliteSchedules
from page.modules.schedules.service import ScheduleService
from page.modules.schedules.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "do something by itself, at a time or when something happens",
        "schedule automatic automatically automate every each daily weekly weekday weekend monday"
        " tuesday wednesday thursday friday saturday sunday morning evening night whenever once"
        " finishes finished regularly repeat trigger",
    )
    context = registry.context
    service = ScheduleService(
        SqliteSchedules(context.database),
        context.sentences,
        context.signals,
        context.events,
        context.notifier,
        context.clock,
        context.settings.zone,
    )
    registry.add_migrations(files("page.modules.schedules") / "migrations")
    add_tools(registry, service)
    registry.add_tile(service.tile)
    registry.add_job(Job("schedules_run", service.run_due, every=timedelta(seconds=30)))
