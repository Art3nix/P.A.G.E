"""The `page actions` command: starts the file with the list, and checks it."""

import argparse

from page.core.registry import Command, Registry
from page.modules.actions.repository import ActionsInFile


def add_command(registry: Registry, actions: ActionsInFile) -> None:
    def configure(parser: argparse.ArgumentParser) -> None:
        choices = parser.add_subparsers(dest="action", required=True, metavar="action")
        choices.add_parser("example", help="create the file with a few examples")
        choices.add_parser("check", help="read the file and show what is in it")

    def run(options: argparse.Namespace) -> str:
        if options.action == "example":
            actions.write_example()
            return f"Edit {actions.path} to your liking. Changes count at once."
        lines = [
            f"{action.name}{' (asks first)' if action.ask else ''}: {' '.join(action.run)}"
            for action in actions.all()
        ]
        return "\n".join(lines) or f"There are no actions in {actions.path}."

    registry.add_command(Command("actions", "set up what P.A.G.E may start", configure, run))
