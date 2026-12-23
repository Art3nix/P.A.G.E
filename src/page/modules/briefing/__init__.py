"""The briefing module: what is on today, on request or every day at a fixed time."""

from datetime import timedelta
from importlib.resources import files

from page.core.registry import Job, Registry
from page.modules.briefing.repository import SqliteSchedule
from page.modules.briefing.service import BriefingService
from page.modules.briefing.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "everything that is on today in one overview",
        "briefing brief overview day agenda plan summary morning start",
    )
    context = registry.context
    service = BriefingService(
        SqliteSchedule(context.database),
        context.sections,
        context.notifier,
        context.clock,
        context.settings.zone,
    )
    registry.add_migrations(files("page.modules.briefing") / "migrations")
    add_tools(registry, service)
    registry.add_job(Job("briefing_send", service.send_daily, every=timedelta(seconds=30)))
