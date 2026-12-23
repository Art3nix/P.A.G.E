"""The advisor module: private conversations about the owner's life, on the owner's hardware."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.advisor.repository import SqliteMemory
from page.modules.advisor.service import AdvisorService
from page.modules.advisor.tools import add_tools


def register(registry: Registry) -> None:
    context = registry.context
    service = AdvisorService(SqliteMemory(context.database), context.clock, context.settings.zone)
    registry.add_migrations(files("page.modules.advisor") / "migrations")
    add_tools(registry, service)
    registry.add_guidance(service.guidance)
