"""The world module: the weather where the owner is, and headlines."""

from importlib.resources import files

from page.core.ports import WorldSource
from page.core.registry import Job, Registry
from page.modules.world.repository import SqliteWorld
from page.modules.world.service import UPDATE_EVERY, WorldService
from page.modules.world.tools import add_tools


def register(registry: Registry, source: WorldSource) -> None:
    registry.set_topic(
        "weather and headlines",
        "weather rain snow sun cold warm hot temperature umbrella forecast wind "
        "news headline headlines happening outside",
    )
    context = registry.context
    service = WorldService(
        source, SqliteWorld(context.database), context.clock, context.settings.zone
    )
    registry.add_migrations(files("page.modules.world") / "migrations")
    add_tools(registry, service)
    registry.add_job(Job("world_update", service.update, every=UPDATE_EVERY))
    registry.add_section("Weather", service.weather_lines)
    registry.add_section("News", service.news_lines)
    registry.add_signals(service.signals, {"weather": "ice, storm or thunder is coming"})
    registry.add_tile(service.tile)
