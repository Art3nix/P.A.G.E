"""`page mail`: connects, refreshes and disconnects the mailbox.

The password is asked for here and nowhere else, so it never passes through the chat, a web page or
the shell's history.
"""

import argparse
from getpass import getpass

from page.core.registry import Command, Registry
from page.modules.mail.models import NoInput
from page.modules.mail.service import MailService


def add_command(registry: Registry, service: MailService) -> None:
    def run(options: argparse.Namespace) -> str:
        match options.action:
            case "connect":
                address = input("Your email address: ")
                password = getpass("App password (it stays invisible): ")
                unread = service.connect(address, password, options.server).unread
                return f"Connected. Unread mails of the last two weeks: {unread}."
            case "disconnect":
                service.disconnect()
                return (
                    "Disconnected. The saved login and the copy are deleted. Now revoke the app"
                    " password where you created it."
                )
            case _:
                return f"Done. Unread: {service.sync(NoInput()).unread}."

    registry.add_command(Command("mail", "connect or refresh your mailbox", _configure, run))


def _configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    connect = actions.add_parser("connect", help="sign in with an app password")
    connect.add_argument("--server", default="", help="IMAP server, if P.A.G.E does not know it")
    actions.add_parser("sync", help="look into the inbox again now")
    actions.add_parser("disconnect", help="forget the login and the copy of the inbox")
