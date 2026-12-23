"""The ideas module: catches ideas as they come, and finds them again."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.ideas.repository import SqliteIdeas
from page.modules.ideas.service import IdeaService
from page.modules.ideas.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "a place for the owner's ideas", "idea ideas thought thoughts note notes write down jot"
    )
    context = registry.context
    service = IdeaService(SqliteIdeas(context.database), context.clock, context.settings.zone)
    registry.add_migrations(files("page.modules.ideas") / "migrations")
    add_tools(registry, service)
    registry.add_section("An idea to look at again", service.worth_another_look)
