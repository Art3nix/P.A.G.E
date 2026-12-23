"""The `page files` command: says which folders P.A.G.E may read.

Only the command line can do this, so that no model can widen what it sees.
"""

import argparse
from pathlib import Path

from pydantic import ValidationError

from page.core.errors import PageError
from page.core.registry import Command, Registry
from page.modules.files.models import AddFolder, ChosenFolder, LookResult, NoInput
from page.modules.files.service import FileService
from page.modules.files.tools import describe_folders


def add_command(registry: Registry, service: FileService) -> None:
    def run(options: argparse.Namespace) -> str:
        try:
            return _run(service, options)
        except ValidationError:
            raise PageError(
                "input_invalid",
                "A name has up to 40 letters, digits, spaces and dashes. Set it with --name.",
            ) from None

    registry.add_command(Command("files", "choose folders to answer from", _configure, run))


def _configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    add = actions.add_parser("add", help="read a folder from now on")
    add.add_argument("folder", type=Path)
    add.add_argument("--name", help="what to call it, if not by its own name")
    add.add_argument("--cloud", action="store_true", help="cloud models may see what is in it")
    actions.add_parser("list", help="show the folders, and the files that could not be read")
    actions.add_parser("read", help="read what has changed now, not within five minutes")
    cloud = actions.add_parser("cloud", help="change whether cloud models may see a folder")
    cloud.add_argument("name")
    cloud.add_argument("allowed", choices=("yes", "no"))
    actions.add_parser("remove", help="forget a folder. Its files stay").add_argument("name")


def _run(service: FileService, options: argparse.Namespace) -> str:
    match options.action:
        case "add":
            path = options.folder.expanduser().resolve()
            request = AddFolder(
                name=options.name or path.name, path=str(path), shared=options.cloud
            )
            return f"{request.name}: {_describe(service.add_folder(request))}"
        case "read":
            folders = service.folders(NoInput()).folders
            for folder in folders:
                service.look_at(folder)
            return describe_folders(service.folders(NoInput()))
        case "cloud":
            shared = options.allowed == "yes"
            service.share(ChosenFolder(name=options.name), shared=shared)
            return f"Cloud models may {'now' if shared else 'no longer'} see {options.name}."
        case "remove":
            service.remove(ChosenFolder(name=options.name))
            return f"I no longer know what is in {options.name}. The files are still there."
        case _:
            unread = [f"  {line}" for line in service.unread()]
            text = describe_folders(service.folders(NoInput()))
            return "\n".join([text, *(["Could not be read:", *unread] if unread else [])])


def _describe(result: LookResult) -> str:
    text = f"{result.read} files read"
    return f"{text}, {result.unread} could not be read" if result.unread else text
