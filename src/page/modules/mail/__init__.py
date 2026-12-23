"""The mail module: reads the owner's inbox and writes drafts. It cannot send."""

from importlib.resources import files

from page.core.ports import MailProvider
from page.core.registry import Registry
from page.modules.mail.cli import add_command
from page.modules.mail.repository import SqliteMails
from page.modules.mail.service import MailService
from page.modules.mail.tools import add_tools


def register(registry: Registry, provider: MailProvider) -> None:
    """Put the module together. `app` chooses the mail service."""
    registry.set_topic(
        "the owner's email: list, read, prepare answers",
        "mail mails email emails inbox message letter unread write wrote written answer reply "
        "respond draft sender newsletter",
    )
    context = registry.context
    service = MailService(
        provider,
        SqliteMails(context.database),
        context.clock,
        context.settings.zone,
        context.notifier,
    )
    registry.add_migrations(files("page.modules.mail") / "migrations")
    add_tools(registry, service)
    add_command(registry, service)
