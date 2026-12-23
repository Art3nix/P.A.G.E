"""The brainstorm module: a partner to think with, who remembers where you were."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.brainstorm.repository import SqliteSessions
from page.modules.brainstorm.service import BrainstormService
from page.modules.brainstorm.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "think something through together",
        "brainstorm think thinking explore ideas decide problem session",
    )
    context = registry.context
    service = BrainstormService(
        SqliteSessions(context.database), context.clock, context.settings.zone
    )
    registry.add_migrations(files("page.modules.brainstorm") / "migrations")
    add_tools(registry, service)
    registry.add_guidance(service.guidance)
