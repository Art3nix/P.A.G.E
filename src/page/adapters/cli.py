"""The `page` command."""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from page.app import MODULES, build_registry
from page.core.backup import back_up, restore
from page.core.clock import SystemClock
from page.core.config import load_settings
from page.core.doctor import examine
from page.core.errors import PageError
from page.core.logging import configure_logging, logged_action
from page.core.migrations import migrate
from page.core.ports import Clock
from page.core.registry import Register, Registry


def main() -> None:
    sys.exit(run(sys.argv[1:], os.environ))


def run(
    arguments: Sequence[str],
    environ: Mapping[str, str],
    clock: Clock | None = None,
    modules: Sequence[Register] = MODULES,
) -> int:
    """Run one command and return its exit code: 0 for success, 1 for failure."""
    clock = clock or SystemClock()
    try:
        settings = load_settings(environ)
        configure_logging(settings.log_level)
        registry = build_registry(settings, clock, modules)
        options = _build_parser(registry).parse_args(arguments)
        with logged_action(f"cli.{options.command}"):
            return _dispatch(options, registry, clock)
    except PageError as error:
        _print_error(error.message)
    except Exception as error:
        # No stack trace: it could show private data.
        _print_error(f"Unexpected problem ({type(error).__name__}). See the log.")
    return 1


def _build_parser(registry: Registry) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="page", description="P.A.G.E, a personal assistant.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    commands.add_parser("doctor", help="check that everything is healthy; changes nothing")
    commands.add_parser("migrate", help="create the database or bring it up to date")
    backup = commands.add_parser("backup", help="copy the database into a folder")
    backup.add_argument("folder", type=Path)
    restoring = commands.add_parser("restore", help="restore a backup; never overwrites a database")
    restoring.add_argument("file", type=Path)
    for command in registry.commands.values():
        if command.name in commands.choices:
            raise PageError("registry_conflict", f"The command {command.name} is built in.")
        command.configure(commands.add_parser(command.name, help=command.help))
    return parser


def _dispatch(options: argparse.Namespace, registry: Registry, clock: Clock) -> int:
    database = registry.context.database
    match options.command:
        case "doctor":
            checks = examine(database, registry.migrations)
            for check in checks:
                _print(f"{'ok  ' if check.ok else 'FAIL'}  {check.name}: {check.detail}")
            return 0 if all(check.ok for check in checks) else 1
        case "migrate":
            applied = migrate(database, registry.migrations, clock)
            for migration in applied:
                _print(f"Applied {migration.label}")
            _print("The database is up to date.")
        case "backup":
            _print(f"Backup written to {back_up(database, options.folder, clock)}")
        case "restore":
            restore(options.file, database.path)
            _print(f"Restored to {database.path}. Run `page migrate`, then `page doctor`.")
        case name:
            _print(registry.commands[name].run(options))
    return 0


def _print(text: str) -> None:
    sys.stdout.write(f"{text}\n")


def _print_error(text: str) -> None:
    sys.stderr.write(f"Error: {text}\n")
