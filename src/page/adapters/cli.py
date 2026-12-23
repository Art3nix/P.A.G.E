"""The `page` command."""

import argparse
import getpass
import os
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path

from page.adapters.models.gemini import save_key
from page.adapters.web.access import replace_key, sign_in_key
from page.adapters.web.server import HOST, serve
from page.app import MODULES, build_router, check_models
from page.core.backup import back_up, restore
from page.core.chat import Chat, Who
from page.core.clock import SystemClock
from page.core.config import load_settings
from page.core.doctor import examine
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.logging import configure_logging, log_failure, logged_action
from page.core.modules import Modules, ModuleSource
from page.core.ports import Clock
from page.core.router import Router
from page.core.runner import ToolRunner


def main() -> None:
    sys.exit(run(sys.argv[1:], os.environ))


def run(
    arguments: Sequence[str],
    environ: Mapping[str, str],
    clock: Clock | None = None,
    sources: Sequence[ModuleSource] = MODULES,
) -> int:
    """Run one command and return its exit code: 0 for success, 1 for failure."""
    try:
        settings = load_settings(environ)
        configure_logging(settings.log_level)
        clock = clock or SystemClock()
        router = build_router(settings, clock)
        modules = Modules(settings, clock, sources, router.background)
        options = _build_parser(modules).parse_args(arguments)
        with logged_action(f"cli.{options.command}"):
            return _dispatch(options, modules, router)
    except PageError as error:
        _print_error(error.message)
    except Exception as error:
        # No stack trace: it could show private data.
        _print_error(f"Unexpected problem ({type(error).__name__}). See the log.")
    return 1


def _build_parser(modules: Modules) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="page", description="P.A.G.E, a personal assistant.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    commands.add_parser("web", help="open the web page to this machine; runs until stopped")
    key = commands.add_parser("key", help="show the key for signing in to the web page")
    key.add_argument("--new", action="store_true", help="replace it, which signs everyone out")
    commands.add_parser("cloud-key", help="save the key for the cloud model; asks for it")
    say = commands.add_parser("say", help="run a typed sentence, as on the web page")
    say.add_argument("words", nargs="+")
    commands.add_parser("doctor", help="check that everything is healthy; changes nothing")
    commands.add_parser("migrate", help="create the database or bring it up to date")
    backup = commands.add_parser("backup", help="copy the database into a folder")
    backup.add_argument("folder", type=Path)
    restoring = commands.add_parser("restore", help="restore a backup; never overwrites a database")
    restoring.add_argument("file", type=Path)
    _add_module_parser(commands.add_parser("module", help="list modules, or switch them on or off"))
    for module in modules.all:
        for command in module.registry.commands.values() if module.registry else ():
            if command.name in commands.choices:
                continue  # A failed module that clashes with a working one.
            added = commands.add_parser(command.name, help=command.help)
            try:
                command.configure(added)
            except Exception as error:
                log_failure("cli.configure", type(error).__name__)
    return parser


def _add_module_parser(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    actions.add_parser("list", help="show every module and its state")
    for action, text in (("on", "switch a module on"), ("off", "switch it off; keeps its data")):
        actions.add_parser(action, help=text).add_argument("name")
    purge = actions.add_parser("purge", help="delete all data of a module that is off or removed")
    purge.add_argument("name")
    purge.add_argument("--backup", type=Path, required=True, help="folder for the backup it makes")


def _dispatch(options: argparse.Namespace, modules: Modules, router: Router) -> int:
    match options.command:
        case "web":
            sign_in_key(modules.settings.data_dir)
            _print(f"Open http://{HOST}:{modules.settings.web_port} and sign in with `page key`.")
            serve(modules, router)
        case "key":
            data_dir = modules.settings.data_dir
            _print(replace_key(data_dir) if options.new else sign_in_key(data_dir))
        case "cloud-key":
            save_key(modules.settings.data_dir, _ask_secret("Gemini key: "))
            _print("Saved. Restart P.A.G.E to use it.")
        case "say":
            return _say(" ".join(options.words), modules, router)
        case "doctor":
            checks = [*examine(modules), *check_models(modules.settings)]
            for check in checks:
                _print(f"{'ok  ' if check.ok else 'FAIL'}  {check.name}: {check.detail}")
            return 0 if all(check.ok for check in checks) else 1
        case "migrate":
            return _migrate(modules)
        case "backup":
            _print(f"Backup written to {back_up(modules.database, options.folder, modules.clock)}")
        case "restore":
            restore(options.file, modules.database.path)
            _print(f"Restored to {modules.database.path}. Run `page migrate`, then `page doctor`.")
        case "module":
            return _module(options, modules)
        case name:
            _print(modules.command(name).run(options))
    return 0


def _say(text: str, modules: Modules, router: Router) -> int:
    runner = ToolRunner(modules)
    # Without a page to come back to, the work happens here and now.
    chat = Chat(
        modules,
        runner,
        InstantRoute(modules, runner),
        router,
        start=lambda work: work(),
    )
    chat.send(text, uuid.uuid4().hex)
    view = chat.view()
    for line in view.lines[1:]:
        _print(line.text)
    if view.approval is not None:
        _print(f"Not done, because it needs your approval on the web page: {view.approval.effect}")
        return 1
    return 1 if view.lines[-1].who is Who.PROBLEM else 0


def _migrate(modules: Modules) -> int:
    results = modules.migrate()
    for result in results:
        for migration in result.applied:
            _print(f"Applied {migration.label}")
        if result.error is not None:
            _print_error(f"{result.module}: {result.error.message}")
    failed = [result.module for result in results if result.error is not None]
    if failed:
        _print("Everything else is up to date.")
        return 1
    _print("The database is up to date.")
    return 0


def _module(options: argparse.Namespace, modules: Modules) -> int:
    match options.action:
        case "list":
            for module in modules.all:
                reason = f": {module.error.message}" if module.error else ""
                _print(f"{module.name}  {module.state.value}{reason}")
        case "purge":
            _purge(options.name, options.backup, modules)
        case action:
            module = modules.switch(options.name, on=action == "on")
            if module.error is not None:
                raise module.error
            _print(f"{module.name} is {module.state.value}.")
    return 0


def _purge(name: str, folder: Path, modules: Modules) -> None:
    tables = modules.purgeable(name)
    _print(f"This deletes all data of {name}: {', '.join(tables) or 'its history'}.")
    _print(f"Type {name} to go on:")
    if sys.stdin.readline().strip() != name:
        raise PageError("not_confirmed", "Nothing was deleted.")
    _print(f"Backup written to {back_up(modules.database, folder, modules.clock)}")
    modules.purge(name)
    _print(f"All data of {name} is deleted.")


def _ask_secret(prompt: str) -> str:
    """Read a secret without showing it. Never take one as an argument: other users see those."""
    return getpass.getpass(prompt) if sys.stdin.isatty() else sys.stdin.readline()


def _print(text: str) -> None:
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()


def _print_error(text: str) -> None:
    sys.stderr.write(f"Error: {text}\n")
