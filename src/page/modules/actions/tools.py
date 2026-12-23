"""The tools for actions. The name of an action runs it without a model."""

from page.core.phrases import Phrase
from page.core.registry import Access, Registry, Tool
from page.modules.actions.models import ActionDone, ActionList, NoInput, RunAction
from page.modules.actions.service import ActionService


def add_tools(registry: Registry, service: ActionService) -> None:
    registry.add_tool(
        Tool(
            "actions_list",
            "List what can be done on this computer.",
            Access.READ,
            NoInput,
            service.overview,
        )
    )
    registry.add_tool(
        Tool(
            "actions_run",
            "Do something on this computer, by its name in actions_list. Only when the owner asks.",
            Access.ADD,
            RunAction,
            service.run,
        )
    )
    registry.add_tool(
        Tool(
            "actions_run_with_approval",
            "The same for an action that needs approval.",
            Access.NEEDS_APPROVAL,
            RunAction,
            service.run_approved,
            service.describe,
        )
    )
    registry.add_phrase(
        Phrase(
            "actions_list",
            (
                "what can you do on (this|the|my) (computer|laptop|machine)",
                "(show|list) [my] actions",
            ),
            _listed,
            "show my actions",
        )
    )
    registry.add_shortcuts(service.shortcuts, _done)


def _done(result: ActionDone) -> str:
    return result.text


def _listed(found: ActionList) -> str:
    lines = [
        f"- {action.name}{' (asks you first)' if action.needs_approval else ''}"
        for action in found.actions
    ]
    return "\n".join(lines) or "Nothing yet. Run `page actions example` for a list to start from."
