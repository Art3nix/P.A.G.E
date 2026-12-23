"""The memory module: an index of topics, and facts that are read only when they are needed."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.memory.cli import add_command
from page.modules.memory.repository import SqliteFacts
from page.modules.memory.service import MemoryService
from page.modules.memory.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "facts about the owner, by topic",
        "remember memory forget prefer preference favourite favorite mind know",
    )
    service = MemoryService(SqliteFacts(registry.context.database), registry.context.clock)
    registry.add_migrations(files("page.modules.memory") / "migrations")
    add_tools(registry, service)
    add_command(registry, service)
    registry.add_recall(service.recall)
    registry.add_tile(service.tile)
