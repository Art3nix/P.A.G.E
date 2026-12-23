"""`page calendar`: connects, refreshes and disconnects the calendar.

The password is asked for here and nowhere else, so it never passes through the chat, a web page or
the shell's history.
"""

import argparse
from getpass import getpass

from page.core.registry import Command, Registry
from page.modules.calendar.models import NoInput
from page.modules.calendar.service import CalendarService, describe_sync


def add_command(registry: Registry, service: CalendarService) -> None:
    def run(options: argparse.Namespace) -> str:
        match options.action:
            case "connect":
                account = input("Email of your Apple Account: ")
                password = getpass("App-specific password (it stays invisible): ")
                return f"Connected. {describe_sync(service.connect(account, password))}"
            case "disconnect":
                service.disconnect()
                return (
                    "Disconnected. The saved login and the copy of the calendar are deleted. Now"
                    " revoke the app-specific password at account.apple.com."
                )
            case _:
                return describe_sync(service.sync(NoInput()))

    registry.add_command(Command("calendar", "connect or refresh the calendar", _configure, run))


def _configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    actions.add_parser("connect", help="sign in to iCloud with an app-specific password")
    actions.add_parser("sync", help="read the calendar again now")
    actions.add_parser("disconnect", help="forget the login and the copy of the calendar")
