"""Composition root: the only place that knows every module."""

from page.core.modules import ModuleSource, installed

# One line per module: the name of its folder in page/modules.
MODULES: tuple[ModuleSource, ...] = (installed("focus"),)
