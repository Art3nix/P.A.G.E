"""The advisor module: private conversations about the owner's life, on the owner's hardware."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.advisor.repository import SqliteMemory
from page.modules.advisor.service import AdvisorService
from page.modules.advisor.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "private talks about the owner's life",
        "advice advise life feel feeling feelings stress sad unhappy "
        "relationship goal goals personal",
    )
    context = registry.context
    service = AdvisorService(SqliteMemory(context.database), context.clock, context.settings.zone)
    registry.add_migrations(files("page.modules.advisor") / "migrations")
    add_tools(registry, service)
    registry.add_guidance(service.guidance)
