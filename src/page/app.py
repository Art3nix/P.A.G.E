"""Composition root: the only place that knows every module."""

from collections.abc import Sequence

from page.core.config import Settings
from page.core.db import Database
from page.core.ports import Clock
from page.core.registry import Context, Register, Registry

# One line per module.
MODULES: tuple[Register, ...] = ()


def build_registry(
    settings: Settings, clock: Clock, modules: Sequence[Register] = MODULES
) -> Registry:
    registry = Registry(Context(settings, clock, Database(settings.database_path)))
    for register in modules:
        register(registry)
    return registry
