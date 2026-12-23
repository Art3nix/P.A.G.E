"""The laptop module: starts programs on the owner's laptop, and looks at its screen."""

from importlib.resources import files

from page.core.registry import Registry
from page.modules.laptop.repository import SqliteOrders
from page.modules.laptop.service import LaptopService
from page.modules.laptop.tools import add_tools


def register(registry: Registry) -> None:
    registry.set_topic(
        "the owner's laptop: start programs from its list, see what is on its screen",
        "laptop screen see look looking display window show open launch start run program app lock "
        "mute sleep volume",
    )
    context = registry.context
    service = LaptopService(SqliteOrders(context.database), context.clock)
    registry.add_migrations(files("page.modules.laptop") / "migrations")
    add_tools(registry, service)
    registry.add_tile(service.tile)
    registry.set_laptop(service)
