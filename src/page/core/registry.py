"""Where modules announce what they offer.

A module exposes one function, `register(registry)`. It builds its service from `registry.context`
and adds its migrations, tools, commands, jobs, phrases and panel. Each module gets a registry of
its own, so a module that fails halfway leaves nothing behind. Adapters read the result through
`core/modules.py` and never import a module.
"""

import argparse
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from importlib.resources.abc import Traversable
from typing import Protocol

from pydantic import BaseModel

from page.core.config import Settings
from page.core.db import Database
from page.core.errors import PageError
from page.core.failures import Failure
from page.core.migrations import Migration, load_migrations
from page.core.phrases import CompiledPhrase, Phrase, compile_phrase
from page.core.ports import Clock, LaptopDoor, Notifier
from page.core.provider import ModelProvider

_NAME = re.compile(r"[a-z][a-z0-9_]*")


class Access(StrEnum):
    """What a tool may do. The brain's permission settings are built from this."""

    READ = "read"
    ADD = "add"
    NEEDS_APPROVAL = "needs_approval"
    """Deletes, overwrites, or saves long-term memory: the owner must approve each call."""


@dataclass(frozen=True)
class Tool[Input: BaseModel]:
    name: str
    description: str
    access: Access
    input_model: type[Input]
    handler: Callable[[Input], BaseModel]
    describe: Callable[[Input], str] | None = None
    """Says exactly what the call would do. Required when the owner must approve it."""
    private: bool = False
    """Whether cloud models must never see this tool or its results."""
    always: bool = False
    """Whether a model gets it with every question. This costs room, so only for a few."""
    slow: bool = False
    """Whether it can take longer than a few seconds, so that the chat must not wait for it."""


class Sourced(BaseModel):
    """A tool result that comes from places where the owner can check it, such as files."""

    def sources(self) -> list[str]:
        """Name each place. The chat shows them, whether or not the model does."""
        raise NotImplementedError


@dataclass(frozen=True)
class Topic:
    """What a module is for, so that its tools are found when a question needs them."""

    text: str
    """One short line for the model, after the module's name."""
    words: str
    """Words that the owner may use for it, separated by spaces."""


@dataclass(frozen=True)
class Command:
    name: str
    help: str
    configure: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace], str]
    """Returns the text to print."""


@dataclass(frozen=True)
class Job:
    """Regular work. It must look up itself what is left to do, and return if there is nothing."""

    name: str
    run: Callable[[], None]
    every: timedelta = timedelta(minutes=1)


@dataclass(frozen=True)
class Guidance:
    """What a module tells the chat model right now, on top of its tools."""

    text: str
    strong: bool = False
    """This conversation needs the strongest model there is."""
    private: bool = False
    """This conversation must stay on hardware that the owner controls."""
    conversation: bool = False
    """This is a longer conversation, so questions and longer answers are welcome."""
    module: str = ""
    """Who says so. `Modules` fills this in."""


@dataclass(frozen=True)
class Section:
    """One module's part of the daily briefing."""

    title: str
    lines: list[str]


@dataclass(frozen=True)
class Button:
    """Something that the owner can do right on the dashboard."""

    label: str
    tool: str
    input: Mapping[str, object] = field(default_factory=dict[str, object])


@dataclass(frozen=True)
class Row:
    """One fact on the dashboard."""

    text: str
    detail: str = ""
    value: str = ""
    """Short, such as "42%" or "16:00"."""
    progress: float | None = None
    """Between 0 and 1, shown as a bar."""
    urgent: bool = False
    button: Button | None = None
    spot: tuple[float, float] | None = None
    """Latitude and longitude, to mark it on the globe."""


class Place(StrEnum):
    """Where on the dashboard a tile goes."""

    YOU = "you"
    WORLD = "world"


@dataclass(frozen=True)
class Tile:
    """One module's part of the dashboard. The dashboard itself draws it."""

    title: str
    rows: list[Row]
    place: Place = Place.WORLD


@dataclass(frozen=True)
class Signal:
    """Something that the owner may want to hear about without asking."""

    key: str
    """The same key is told only once."""
    text: str
    urgent: bool = False
    """Whether it may interrupt at night or while the owner wants quiet."""
    event: str = ""
    """What kind of thing this is, if schedules can wait for it. One of the `events` that the module
    gave to `add_signals`."""
    silent: bool = False
    """Only for schedules. The owner is not told, or knows already."""


@dataclass(frozen=True)
class Shortcut:
    """A name that the owner can say or press to run a tool, such as the name of a protocol."""

    name: str
    tool: str
    input: Mapping[str, object] = field(default_factory=dict[str, object])


@dataclass(frozen=True)
class Reply:
    text: str
    tool: str | None
    """The tool that ran, or None if the sentence was not understood."""


class Sentences(Protocol):
    """Runs typed sentences without a model, for a module that puts several of them together."""

    def answer(
        self, sentence: str, request_key: str | None = None, *, private: bool = False
    ) -> Reply: ...

    def tool_for(self, sentence: str) -> str | None:
        """The tool that a sentence would run, or None. Runs nothing."""
        ...

    def examples(self) -> list[str]: ...


def _no_backup() -> str:
    raise PageError("backup_failed", "No backup can be made here.")


@dataclass(frozen=True)
class Context:
    """The shared parts that a module builds its service from.

    `database` is locked to the tables of that module, and `notifier` sends in its name.
    """

    settings: Settings
    clock: Clock
    database: Database
    notifier: Notifier
    sections: Callable[[], list[Section]]
    """Collects what all modules have for the briefing."""
    model: ModelProvider | None = None
    """A language model for the module's own work, if there is one."""
    signals: Callable[[], list[Signal]] = list[Signal]
    """Collects what all modules noticed."""
    events: Callable[[], dict[str, str]] = dict[str, str]
    """Every kind of event that a signal can have now, with what it means."""
    sentences: Callable[[], Sentences | None] = lambda: None
    """The instant route. Ask for it when it is needed: it starts after the modules."""
    back_up: Callable[[], str] = _no_backup
    """Copies the whole database into the backup folder, and returns the name of the copy."""
    failures: Callable[[], list[Failure]] = list[Failure]
    """What failed in this process since the last call. Only one module can use it."""


@dataclass(frozen=True)
class ShortcutSource:
    """A module's shortcuts, and how to word what they did."""

    read: Callable[[], list[Shortcut]]
    reply: Callable[[BaseModel], str]


@dataclass
class Registry:
    """What one module offers."""

    module: str
    context: Context
    migrations: list[Migration] = field(default_factory=list[Migration])
    tools: dict[str, Tool[BaseModel]] = field(default_factory=dict[str, Tool[BaseModel]])
    commands: dict[str, Command] = field(default_factory=dict[str, Command])
    jobs: dict[str, Job] = field(default_factory=dict[str, Job])
    phrases: list[CompiledPhrase] = field(default_factory=list[CompiledPhrase])
    guidance: list[Callable[[], Guidance | None]] = field(
        default_factory=list[Callable[[], Guidance | None]]
    )
    sections: list[tuple[str, Callable[[], list[str]]]] = field(
        default_factory=list[tuple[str, Callable[[], list[str]]]]
    )
    recalls: list[Callable[[str, bool], str]] = field(
        default_factory=list[Callable[[str, bool], str]]
    )
    refusals: list[Callable[[str, bool], None]] = field(
        default_factory=list[Callable[[str, bool], None]]
    )
    tiles: list[Callable[[], Tile]] = field(default_factory=list[Callable[[], Tile]])
    waiting: list[Callable[[], list[Row]]] = field(default_factory=list[Callable[[], list[Row]]])
    signals: list[Callable[[], list[Signal]]] = field(
        default_factory=list[Callable[[], list[Signal]]]
    )
    events: dict[str, str] = field(default_factory=dict[str, str])
    shortcuts: list[ShortcutSource] = field(default_factory=lambda: list[ShortcutSource]())
    panel: Traversable | None = None
    topic: Topic | None = None
    laptop: LaptopDoor | None = None

    def add_migrations(self, folder: Traversable) -> None:
        if self.migrations:
            raise PageError(
                "registry_conflict", f"Migrations of {self.module} are registered twice."
            )
        self.migrations.extend(load_migrations(self.module, folder))

    def set_topic(self, text: str, words: str) -> None:
        """Say what the module is for, and which words of the owner point to it."""
        self.topic = Topic(text, words)

    def add_tool[Input: BaseModel](self, tool: Tool[Input]) -> None:
        if tool.access is Access.NEEDS_APPROVAL and tool.describe is None:
            raise PageError(
                "registry_invalid", f"{tool.name} needs approval, so it must describe its effect."
            )
        # The runner always validates input with tool.input_model before calling the handler.
        _add(self.tools, tool.name, tool, "tool")  # pyright: ignore[reportArgumentType]

    def add_command(self, command: Command) -> None:
        _add(self.commands, command.name, command, "command")

    def add_job(self, job: Job) -> None:
        _add(self.jobs, job.name, job, "job")

    def add_phrase[Output: BaseModel](self, phrase: Phrase[Output]) -> None:
        """Let typed sentences run one of this module's tools. Add the tool first."""
        tool = self.tools.get(phrase.tool)
        if tool is None:
            raise PageError("registry_invalid", f"A phrase uses the unknown tool {phrase.tool}.")
        if tool.access is Access.NEEDS_APPROVAL:
            raise PageError(
                "registry_invalid", f"{phrase.tool} needs approval, so a phrase cannot run it."
            )
        self.phrases.append(compile_phrase(phrase))  # pyright: ignore[reportArgumentType]

    def add_guidance(self, function: Callable[[], Guidance | None]) -> None:
        """Tell the chat model how to use this module. Asked before every question to a model."""
        self.guidance.append(function)

    def add_section(self, title: str, lines: Callable[[], list[str]]) -> None:
        """Add to the daily briefing. `lines` must be quick, and returns [] if there is nothing."""
        self.sections.append((title, lines))

    def add_recall(self, function: Callable[[str, bool], str]) -> None:
        """Tell the chat model what is known about a question, or return "".

        `function` gets the question, and whether private things may be used.
        """
        self.recalls.append(function)

    def add_refusal(self, function: Callable[[str, bool], None]) -> None:
        """Hear when a model said that it cannot do what the owner asked.

        `function` gets the owner's words, and whether they are private.
        """
        self.refusals.append(function)

    def add_tile(self, function: Callable[[], Tile]) -> None:
        """Show facts on the dashboard. `function` is asked every few seconds, so be quick."""
        self.tiles.append(function)

    def add_waiting(self, function: Callable[[], list[Row]]) -> None:
        """List what waits for a decision of the owner, for the "Needs you" card of the dashboard.

        Like a tile, it is asked every few seconds.
        """
        self.waiting.append(function)

    def add_signals(
        self, function: Callable[[], list[Signal]], events: Mapping[str, str] | None = None
    ) -> None:
        """Say what the owner should hear about unasked. Asked every minute, so it must be quick.

        `events` names the kinds that schedules can wait for, such as `{"done": "a job is done"}`.
        """
        self.signals.append(function)
        self.events.update(events or {})

    def add_shortcuts[Output: BaseModel](
        self, function: Callable[[], list[Shortcut]], reply: Callable[[Output], str]
    ) -> None:
        """Let names that the owner chose run tools. `reply` turns the result into the answer."""
        self.shortcuts.append(ShortcutSource(function, reply))  # pyright: ignore[reportArgumentType]

    def set_panel(self, script: Traversable) -> None:
        """Give the module a panel on the web page: a JavaScript module that exports `mount`."""
        self.panel = script

    def set_laptop(self, door: LaptopDoor) -> None:
        """Hand orders to the owner's laptop. The web server passes on what the laptop says."""
        self.laptop = door


type Register = Callable[[Registry], None]


def _add[Item](items: dict[str, Item], name: str, item: Item, kind: str) -> None:
    if not _NAME.fullmatch(name):
        raise PageError("registry_invalid", f"Invalid {kind} name: {name}")
    if name in items:
        raise PageError("registry_conflict", f"The {kind} {name} is registered twice.")
    items[name] = item
