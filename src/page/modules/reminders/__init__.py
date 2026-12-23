"""The reminders module: things to do, and messages at the right time."""

from datetime import timedelta
from importlib.resources import files

from page.core.registry import Job, Registry
from page.modules.reminders.repository import SqliteReminders
from page.modules.reminders.service import ReminderService
from page.modules.reminders.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "things to do, and messages at the right time",
        "remind reminder reminders task tasks todo list later forget call buy "
        "due deadline snooze minutes hour",
    )
    context = registry.context
    service = ReminderService(
        SqliteReminders(context.database), context.notifier, context.clock, context.settings.zone
    )
    registry.add_migrations(files("page.modules.reminders") / "migrations")
    add_tools(registry, service)
    registry.add_job(Job("reminders_send", service.send_due, every=timedelta(seconds=15)))
    registry.add_section("To do today", service.for_today)
    registry.add_section("To do, without a date", service.without_date)
    registry.add_tile(service.tile)
