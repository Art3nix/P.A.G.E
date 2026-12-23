"""The initiative module: P.A.G.E speaks first when something matters."""

from importlib.resources import files

from page.core.registry import Job, Registry
from page.modules.initiative.repository import SqliteTold
from page.modules.initiative.service import InitiativeService
from page.modules.initiative.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "when P.A.G.E may speak without being asked",
        "quiet silent silence disturb interrupt alone notify night",
    )
    context = registry.context
    service = InitiativeService(
        SqliteTold(context.database),
        context.signals,
        context.notifier,
        context.clock,
        context.settings.zone,
    )
    registry.add_migrations(files("page.modules.initiative") / "migrations")
    add_tools(registry, service)
    registry.add_job(Job("initiative_look", service.look))
