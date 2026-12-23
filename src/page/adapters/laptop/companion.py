"""`page-laptop`, the small program that lets P.A.G.E work on the owner's laptop.

It asks P.A.G.E for orders, and there are only two kinds: start an action from the list that the
owner wrote on the laptop, or look at the screen. It opens no port and takes no commands or files.
A picture of the screen never leaves the laptop, only the answer about it does.
"""

import argparse
import getpass
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from page.adapters.keys import read_secret, save_secret
from page.adapters.laptop.link import PageLink, checked_address
from page.adapters.laptop.screen import Screen, can_take_pictures
from page.adapters.machine.local import LocalMachine, LocalStarter
from page.core.errors import PageError
from page.core.ports import (
    LaptopAction,
    LaptopReport,
    Machine,
    Order,
    OrderKind,
    OrderResult,
    Starter,
)
from page.core.programs import Action, ActionsInFile

FOLDER = Path.home() / ".page-laptop"
SETTINGS_NAME = "settings.json"
KEY_NAME = "laptop-key"
LONGEST_RESULT = 8000
LONGEST_PAUSE = 60
WINDOWS_EXAMPLE = {
    "actions": [
        {
            "name": "open the browser",
            "run": ["cmd.exe", "/c", "start", "", "https://www.example.com"],
            "says": "Here you go.",
        },
        {
            "name": "open notepad",
            "run": ["cmd.exe", "/c", "start", "", "notepad.exe"],
            "says": "Here you go.",
        },
        {
            "name": "lock the laptop",
            "run": ["rundll32.exe", "user32.dll,LockWorkStation"],
            "says": "Locked.",
        },
        {
            "name": "mute the sound",
            "run": [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "(New-Object -ComObject WScript.Shell).SendKeys([char]173)",
            ],
            "says": "Silence it is.",
        },
        {
            "name": "shut the laptop down",
            "run": ["shutdown.exe", "/s", "/t", "30"],
            "ask": True,
            "says": "Good night. It switches off in 30 seconds.",
        },
    ]
}


class CompanionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server: str
    model: str = ""
    """A model in Ollama on this laptop that can see. Without one, P.A.G.E cannot look."""


class Sight(Protocol):
    def look(self, question: str) -> str: ...


class Companion:
    """Does orders, and says how the laptop is."""

    def __init__(
        self, actions: ActionsInFile, starter: Starter, machine: Machine, screen: Sight | None
    ) -> None:
        self._actions = actions
        self._starter = starter
        self._machine = machine
        self._screen = screen

    def report(self) -> LaptopReport:
        actions: list[Action] = []
        problem = ""
        try:
            actions = self._actions.all()
        except PageError as error:
            problem = error.message[:500]
        return LaptopReport(
            actions=[
                LaptopAction(name=action.name, asks=action.ask, does=" ".join(action.run)[:1000])
                for action in actions
            ],
            can_look=self._screen is not None,
            status=self._status(),
            problem=problem,
        )

    def do(self, order: Order) -> OrderResult:
        """Do one order. Whatever goes wrong becomes the answer."""
        try:
            text, worked = self._do(order), True
        except PageError as error:
            text, worked = error.message, False
        except Exception as error:
            text, worked = f"Something went wrong ({type(error).__name__}).", False
        return OrderResult(id=order.id, worked=worked, text=text[:LONGEST_RESULT])

    def _do(self, order: Order) -> str:
        if order.kind is OrderKind.LOOK:
            if self._screen is None:
                raise PageError("no_model", "No model that can see is set up here.")
            return self._screen.look(order.text)
        # Read again, so that only what the file says now can start.
        wanted = order.text.casefold()
        action = next(
            (item for item in self._actions.all() if item.name.casefold() == wanted), None
        )
        if action is None:
            raise PageError("action_unknown", f"There is no action called {order.text}.")
        if action.ask and order.kind is not OrderKind.RUN_APPROVED:
            raise PageError("action_needs_approval", f"“{action.name}” needs your approval.")
        self._starter.start(action.run)
        return action.says

    def _status(self) -> list[str]:
        try:
            vitals = self._machine.vitals()
        except PageError as error:
            return [error.message]
        lines = [
            f"Processor {vitals.processor:.0%}, memory {vitals.memory:.0%}",
            f"Disk {vitals.disk:.0%} full, {vitals.disk_free / 1e9:.0f} GB free",
        ]
        lines += [
            f"{card.name}: {card.load:.0%}, {card.temperature:.0f} °C" for card in vitals.cards
        ]
        if vitals.battery is not None:
            plug = ", charging" if vitals.plugged_in else ""
            lines.append(f"Battery {vitals.battery:.0%}{plug}")
        return lines


def serve(
    link: PageLink,
    companion: Companion,
    say: Callable[[str], None],
    pause: Callable[[float], None] = time.sleep,
) -> None:
    """Ask for orders until the program is stopped. A lost connection is tried again."""
    wait, said = 1, ""
    while True:
        try:
            order = link.ask(companion.report())
        except PageError as error:
            if error.message != said:
                say(error.message)
                said = error.message
            pause(wait)
            wait = min(wait * 2, LONGEST_PAUSE)
            continue
        if said != "connected":
            say("Connected.")
            said = "connected"
        wait = 1
        if order is not None:
            # On the side, so that P.A.G.E sees that the laptop is still there.
            threading.Thread(target=_carry_out, args=(link, companion, order), daemon=True).start()


def _carry_out(link: PageLink, companion: Companion, order: Order) -> None:
    result = companion.do(order)
    try:
        link.answer(result)
    except PageError:
        return  # P.A.G.E says by itself that the laptop did not answer.


def main() -> None:
    sys.exit(run(sys.argv[1:]))


def run(arguments: Sequence[str], folder: Path = FOLDER) -> int:
    """Run one command and return its exit code: 0 for success, 1 for failure."""
    try:
        options = _parser().parse_args(arguments)
        actions = ActionsInFile(folder, WINDOWS_EXAMPLE)
        match options.command:
            case "connect":
                _connect(folder, options.server, options.model)
            case "example":
                actions.write_example()
                _print(f"Edit {actions.path} to your liking. Changes count at once.")
            case "check":
                _check(folder, actions)
            case _:
                serve(*_open(folder, actions), _print)
    except PageError as error:
        _print(f"Error: {error.message}")
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="page-laptop", description="Lets P.A.G.E work on this laptop. Runs until stopped."
    )
    commands = parser.add_subparsers(dest="command", metavar="command")
    connect = commands.add_parser("connect", help="set the address of P.A.G.E; asks for the key")
    connect.add_argument("server", help="such as https://page.example")
    connect.add_argument("--model", default="", help="a model in Ollama here that can see")
    commands.add_parser("example", help="create the list of actions with a few examples")
    commands.add_parser("check", help="show what P.A.G.E may do here, and try the connection")
    return parser


def _connect(folder: Path, server: str, model: str) -> None:
    checked_address(server)
    prompt = "Key from `page laptop-key` (not shown): "
    key = getpass.getpass(prompt) if sys.stdin.isatty() else sys.stdin.readline()
    save_secret(folder, KEY_NAME, key, "laptop")
    settings = CompanionSettings(server=server, model=model)
    try:
        (folder / SETTINGS_NAME).write_text(settings.model_dump_json(indent=2), encoding="utf-8")
    except OSError:
        raise PageError("settings_unwritable", f"Cannot write in {folder}.") from None
    _print("Saved. Try it with `page-laptop check`.")


def _check(folder: Path, actions: ActionsInFile) -> None:
    link, companion = _open(folder, actions)
    for action in actions.all():
        _print(f"{action.name}{' (asks first)' if action.ask else ''}: {' '.join(action.run)}")
    report = companion.report()
    _print("It can look at the screen." if report.can_look else "It cannot look at the screen.")
    _print("Trying the connection. This takes up to half a minute.")
    order = link.ask(report)
    if order is not None:
        link.answer(companion.do(order))
    _print("P.A.G.E answers.")


def _open(folder: Path, actions: ActionsInFile) -> tuple[PageLink, Companion]:
    key = read_secret(folder, KEY_NAME)
    try:
        text = (folder / SETTINGS_NAME).read_text(encoding="utf-8")
        settings = CompanionSettings.model_validate_json(text)
    except (OSError, ValidationError):
        settings = None
    if key is None or settings is None:
        raise PageError("not_connected", "Run `page-laptop connect <address of P.A.G.E>` first.")
    screen = Screen(settings.model) if settings.model and can_take_pictures() else None
    machine = LocalMachine(folder)
    return PageLink(settings.server, key), Companion(actions, LocalStarter(), machine, screen)


def _print(text: str) -> None:
    # Started without a window, there is nowhere to write.
    if sys.stdout is not None:  # pyright: ignore[reportUnnecessaryComparison]
        sys.stdout.write(f"{text}\n")
        sys.stdout.flush()
