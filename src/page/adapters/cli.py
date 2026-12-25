"""The `page` command."""

import argparse
import getpass
import os
import sys
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path

from page.adapters.internet.web import save_search_key
from page.adapters.models.gemini import save_key
from page.adapters.recognition.owner import OwnerCheck, Senses
from page.adapters.web.access import (
    laptop_key,
    replace_key,
    replace_laptop_key,
    sign_in_key,
)
from page.adapters.web.server import HOST, serve
from page.app import MODULES, build_router, check_models, with_call
from page.core.backup import back_up, restore
from page.core.chat import Chat, Who
from page.core.clock import SystemClock
from page.core.config import load_settings
from page.core.doctor import examine
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.logging import configure_logging, log_failure, logged_action
from page.core.modules import Modules, ModuleSource
from page.core.ports import Clock, Speech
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
            return _dispatch(options, modules, router, sources)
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
    discord = commands.add_parser("discord", help="answer on Discord; runs until stopped")
    setup = discord.add_mutually_exclusive_group()
    setup.add_argument("--set-token", action="store_true", help="store the bot token, typed hidden")
    setup.add_argument(
        "--download-speech", action="store_true", help="download the speech models, up to 200 MB"
    )
    owner = commands.add_parser("owner", help="show whether P.A.G.E knows your voice and face")
    change = owner.add_mutually_exclusive_group()
    change.add_argument(
        "--download", action="store_true", help="download the recognition models, about 37 MB"
    )
    change.add_argument("--forget", action="store_true", help="delete what it learned of you")
    key = commands.add_parser("key", help="show the key for signing in to the web page")
    key.add_argument("--new", action="store_true", help="replace it, which signs everyone out")
    laptop = commands.add_parser("laptop-key", help="show the key for connecting your laptop")
    laptop.add_argument("--new", action="store_true", help="replace it, which locks the laptop out")
    commands.add_parser("cloud-key", help="save the key for the cloud model; asks for it")
    commands.add_parser("search-key", help="save the key for searching the web; asks for it")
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


def _dispatch(
    options: argparse.Namespace,
    modules: Modules,
    router: Router,
    sources: Sequence[ModuleSource],
) -> int:
    match options.command:
        case "web":
            sign_in_key(modules.settings.data_dir)
            _print(f"Open http://{HOST}:{modules.settings.web_port} and sign in with `page key`.")
            _print(f"The dashboard is at http://{HOST}:{modules.settings.web_port}/dashboard")
            serve(modules, router, lambda: _open_speech(modules), _owner_check(modules))
        case "discord":
            _discord(options, modules, router, sources)
        case "owner":
            _owner(options, modules)
        case "key":
            data_dir = modules.settings.data_dir
            _print(replace_key(data_dir) if options.new else sign_in_key(data_dir))
        case "laptop-key":
            data_dir = modules.settings.data_dir
            _print(replace_laptop_key(data_dir) if options.new else laptop_key(data_dir))
        case "cloud-key":
            save_key(modules.settings.data_dir, _ask_secret("Gemini key: "))
            _print("Saved. Restart P.A.G.E to use it.")
        case "search-key":
            save_search_key(modules.settings.data_dir, _ask_secret("Tavily key: "))
            _print("Saved. The agents can search the web now.")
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


def _discord(
    options: argparse.Namespace,
    modules: Modules,
    router: Router,
    sources: Sequence[ModuleSource],
) -> None:
    data_dir = modules.settings.data_dir
    if options.download_speech:
        # Optional parts are imported here, so that everything else works without them.
        from page.adapters.speech.models import LISTENER, download_models, find_voice

        voice = find_voice(modules.settings.voice)
        _print("Downloading. This can take a few minutes.")
        download_models(data_dir, (LISTENER, voice.model))
        _print("P.A.G.E can hear and speak now.")
        return
    from page.adapters.discord.access import read_token, save_token

    if options.set_token:
        save_token(data_dir, _ask_secret("Bot token (not shown): "))
        _print("Stored. Run `page discord` to connect.")
        return
    token = read_token(data_dir)
    try:
        from page.adapters.discord.bot import CallLink, serve
    except ImportError:
        raise PageError("not_installed", "Run `uv sync --extra discord --extra speech`.") from None
    speech = _load_speech(modules)
    link = CallLink()
    connected = Modules(modules.settings, modules.clock, with_call(link, sources), modules.model)
    _print("Connecting to Discord. Stop with Ctrl+C.")
    serve(connected, router, speech, token, link)


def _owner(options: argparse.Namespace, modules: Modules) -> None:
    check = _owner_check(modules)
    if options.download:
        from page.adapters.recognition.models import download_models

        _print("Downloading. This can take a minute.")
        download_models(modules.settings.data_dir)
        _print("Ready. Press 'Know me' on the dashboard to teach P.A.G.E your voice and face.")
    elif options.forget:
        check.forget()
        _print("Forgotten. P.A.G.E answers to every voice again.")
    else:
        known = check.known()
        _print(f"voice  {'known' if known.voice else 'not known: every voice counts'}")
        _print(f"face   {'known' if known.faces else 'not known'}")


def _owner_check(modules: Modules) -> OwnerCheck:
    def load() -> Senses:
        try:
            from page.adapters.recognition.local import LocalSenses

            return LocalSenses(modules.settings.data_dir)
        except ImportError:
            raise PageError(
                "not_installed", "To recognise your voice, run `uv sync` with `--extra speech`."
            ) from None

    return OwnerCheck(modules.settings.data_dir, load)


def _load_speech(modules: Modules) -> Speech | None:
    """Speech is optional. Without it, the bot reads and writes."""
    try:
        return _open_speech(modules)
    except PageError as error:
        _print(f"No voice: {error.message}")
    return None


def _open_speech(modules: Modules) -> Speech:
    try:
        from page.adapters.speech.local import LocalSpeech
        from page.adapters.speech.models import find_voice
    except ImportError:
        raise PageError(
            "not_installed", "To add a voice, run `uv sync --extra discord --extra speech`."
        ) from None
    return LocalSpeech(modules.settings.data_dir, find_voice(modules.settings.voice))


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
