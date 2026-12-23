"""The logic of the actions module: a fixed list of programs that P.A.G.E may start.

The owner writes the list into a file. A model can only choose a name from it. It cannot add an
action, change one or pass anything along, so the worst it can do is start something from the list.
"""

from typing import Protocol

from page.core.errors import PageError
from page.core.ports import Starter
from page.core.programs import Action
from page.core.registry import Shortcut
from page.modules.actions.models import (
    ActionDone,
    ActionInfo,
    ActionList,
    NoInput,
    RunAction,
)


class Actions(Protocol):
    """Where the list is kept."""

    def all(self) -> list[Action]: ...


class ActionService:
    def __init__(self, actions: Actions, starter: Starter) -> None:
        self._actions = actions
        self._starter = starter

    def overview(self, request: NoInput) -> ActionList:
        del request
        return ActionList(
            actions=[
                ActionInfo(name=action.name, needs_approval=action.ask)
                for action in self._actions.all()
            ]
        )

    def run(self, request: RunAction) -> ActionDone:
        action = self._get(request.name)
        if action.ask:
            raise PageError(
                "action_needs_approval",
                f"“{action.name}” needs the owner's approval. Use actions_run_with_approval.",
            )
        return self._start(action)

    def run_approved(self, request: RunAction) -> ActionDone:
        return self._start(self._get(request.name))

    def describe(self, request: RunAction) -> str:
        action = self._get(request.name)
        return f"Run “{action.name}” on this computer: {' '.join(action.run)}"

    def shortcuts(self) -> list[Shortcut]:
        return [
            Shortcut(action.name, "actions_run", {"name": action.name})
            for action in self._actions.all()
            if not action.ask
        ]

    def _start(self, action: Action) -> ActionDone:
        self._starter.start(action.run)
        return ActionDone(name=action.name, text=action.says)

    def _get(self, name: str) -> Action:
        wanted = name.casefold()
        for action in self._actions.all():
            if action.name.casefold() == wanted:
                return action
        raise PageError("action_unknown", f"There is no action called {name}.")
