"""The actions module: things that P.A.G.E may do on this computer, from a list by the owner."""

from page.core.ports import Starter
from page.core.registry import Registry
from page.modules.actions.cli import add_command
from page.modules.actions.repository import ActionsInFile
from page.modules.actions.service import ActionService
from page.modules.actions.tools import add_tools


def register(registry: Registry, starter: Starter) -> None:
    registry.set_topic(
        "start programs from the owner's list on this computer",
        "open launch start run program app lock mute sleep turn switch volume computer laptop",
    )
    actions = ActionsInFile(registry.context.settings.data_dir)
    add_tools(registry, ActionService(actions, starter))
    add_command(registry, actions)
