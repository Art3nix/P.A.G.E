"""The protocols module: routines with a name, such as "good morning"."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.protocols.repository import SqliteProtocols
from page.modules.protocols.service import ProtocolService
from page.modules.protocols.tools import add_tools


def register(registry: Registry) -> None:
    context = registry.context
    service = ProtocolService(SqliteProtocols(context.database), context.clock, context)
    registry.add_migrations(files("page.modules.protocols") / "migrations")
    add_tools(registry, service)
