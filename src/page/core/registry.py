"""Where modules announce what they offer.

A module exposes one function, `register(registry)`. It builds its service from `registry.context`
and adds its migrations, tools, commands, jobs, phrases and panel. Each module gets a registry of
its own, so a module that fails halfway leaves nothing behind. Adapters read the result through
`core/modules.py` and never import a module.
"""

import argparse
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from importlib.resources.abc import Traversable

from pydantic import BaseModel

from page.core.config import Settings
from page.core.db import Database
from page.core.errors import PageError
from page.core.migrations import Migration, load_migrations
from page.core.phrases import CompiledPhrase, Phrase, compile_phrase
from page.core.ports import Clock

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


@dataclass(frozen=True)
class Command:
    name: str
    help: str
    configure: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace], str]
    """Returns the text to print."""


@dataclass(frozen=True)
class Job:
    """Work for the scheduler. Timing rules are added with the scheduler in Phase 5."""

    name: str
    run: Callable[[], None]


@dataclass(frozen=True)
class Context:
    """The shared parts that a module builds its service from.

    `database` is locked to the tables of that module.
    """

    settings: Settings
    clock: Clock
    database: Database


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
    panel: Traversable | None = None

    def add_migrations(self, folder: Traversable) -> None:
        if self.migrations:
            raise PageError(
                "registry_conflict", f"Migrations of {self.module} are registered twice."
            )
        self.migrations.extend(load_migrations(self.module, folder))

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

    def set_panel(self, script: Traversable) -> None:
        """Give the module a panel on the web page: a JavaScript module that exports `mount`."""
        self.panel = script


type Register = Callable[[Registry], None]


def _add[Item](items: dict[str, Item], name: str, item: Item, kind: str) -> None:
    if not _NAME.fullmatch(name):
        raise PageError("registry_invalid", f"Invalid {kind} name: {name}")
    if name in items:
        raise PageError("registry_conflict", f"The {kind} {name} is registered twice.")
    items[name] = item
