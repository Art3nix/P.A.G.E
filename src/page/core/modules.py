"""Loads the modules, and keeps a problem in one of them away from the rest.

Every module is imported, registered and checked on its own. If any of that fails, only that module
is marked as failed, with the reason, and everything else carries on. The owner can also switch a
module off, which leaves its data alone, or purge the data of one that is off.
"""

import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from importlib import import_module
from importlib.resources import files
from threading import RLock

from pydantic import BaseModel

from page.core.backup import back_up
from page.core.config import Settings
from page.core.db import Database, owns, restricted
from page.core.errors import PageError
from page.core.failures import FAILURES
from page.core.logging import log_failure
from page.core.migrations import Migration, load_migrations, migrate, pending_migrations
from page.core.outbox import Outbox
from page.core.ports import Clock, LaptopDoor
from page.core.provider import ModelProvider
from page.core.registry import (
    Command,
    Context,
    Guidance,
    Register,
    Registry,
    Row,
    Section,
    Sentences,
    Shortcut,
    ShortcutSource,
    Signal,
    Tile,
    Tool,
)

# No underscore, so that the tables of one module can never look like those of another.
_MODULE_NAME = re.compile(r"[a-z][a-z0-9]*")
_RESERVED_NAMES = {"core", "page", "schema", "sqlite"}
BUILT_IN_COMMANDS = frozenset(
    {
        "backup",
        "cloud-key",
        "discord",
        "doctor",
        "key",
        "laptop-key",
        "migrate",
        "module",
        "owner",
        "restore",
        "say",
        "search-key",
        "web",
    }
)


class State(StrEnum):
    ON = "on"
    OFF = "off"
    FAILED = "failed"


@dataclass(frozen=True)
class ModuleSource:
    """Where a module comes from. `load` runs only when the module is switched on."""

    name: str
    load: Callable[[], Register]


@dataclass(frozen=True)
class Module:
    name: str
    state: State
    registry: Registry | None = None
    """Missing when the module is off or could not register."""
    error: PageError | None = None


@dataclass(frozen=True)
class MigrationResult:
    module: str
    applied: list[Migration]
    error: PageError | None = None


def installed(name: str) -> ModuleSource:
    """A module in the folder `page/modules/<name>`, imported only when it is needed."""

    def load() -> Register:
        return import_module(f"page.modules.{name}").register

    return ModuleSource(name, load)


def core_migrations() -> list[Migration]:
    return load_migrations("core", files("page.core") / "schema")


class Modules:
    """The modules as they are now. Adapters get everything a module offers from here."""

    def __init__(
        self,
        settings: Settings,
        clock: Clock,
        sources: Sequence[ModuleSource],
        model: ModelProvider | None = None,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.database = Database(settings.database_path)
        self.outbox = Outbox(self.database, clock)
        self.model = model
        self.sentences: Sentences | None = None
        """The instant route, once there is one. It sets this itself."""
        FAILURES.attach()
        self._sources = sources
        self._lock = RLock()
        self._version = self._read_version()
        self._all = self._load()

    @property
    def all(self) -> Sequence[Module]:
        return self._all

    @property
    def active(self) -> list[Registry]:
        """What the working modules offer."""
        return [
            module.registry
            for module in self._all
            if module.state is State.ON and module.registry is not None
        ]

    @property
    def laptop(self) -> LaptopDoor | None:
        """Where the owner's laptop asks for orders, if a working module has any."""
        return next((registry.laptop for registry in self.active if registry.laptop), None)

    def tool(self, name: str) -> Tool[BaseModel]:
        """Find a tool by name, or raise the reason why it cannot be used."""
        registry = self._owner(lambda registry: name in registry.tools)
        if registry is None:
            raise PageError(
                "tool_unknown", f"There is no tool called {name}, or its module is off."
            )
        return registry.tools[name]

    def command(self, name: str) -> Command:
        """Find a module's command, or raise the reason why it cannot be used."""
        registry = self._owner(lambda registry: name in registry.commands)
        if registry is None:
            raise PageError("command_unknown", f"There is no command called {name}.")
        return registry.commands[name]

    def guidance(self) -> list[Guidance]:
        """What the working modules want the chat model to know right now."""
        found: list[Guidance] = []
        for registry in self.active:
            for function in registry.guidance:
                try:
                    guidance = function()
                except Exception as error:
                    log_failure("module.guidance", type(error).__name__)
                    continue
                if guidance is not None:
                    found.append(replace(guidance, module=registry.module))
        return found

    def sections(self) -> list[Section]:
        """What the working modules have for the briefing. One that fails says so."""
        found: list[Section] = []
        for registry in self.active:
            for title, function in registry.sections:
                try:
                    lines = function()
                except Exception as error:
                    log_failure("module.section", type(error).__name__)
                    lines = [f"{registry.module} could not be read."]
                if lines:
                    found.append(Section(title, lines))
        return found

    def recall(self, question: str, *, private: bool) -> list[str]:
        """What the working modules know about a question."""
        found: list[str] = []
        for registry in self.active:
            for function in registry.recalls:
                try:
                    text = function(question, private)
                except Exception as error:
                    log_failure("module.recall", type(error).__name__)
                    continue
                if text:
                    found.append(text)
        return found

    def refused(self, question: str, *, private: bool) -> None:
        """Tell the working modules that a model could not do what the owner asked."""
        for registry in self.active:
            for function in registry.refusals:
                try:
                    function(question, private)
                except Exception as error:
                    log_failure("module.refused", type(error).__name__)

    def tiles(self) -> list[Tile]:
        """What the working modules show on the dashboard. One that fails says so."""
        found: list[Tile] = []
        for registry in self.active:
            for function in registry.tiles:
                try:
                    tile = function()
                except Exception as error:
                    log_failure("module.tile", type(error).__name__)
                    tile = Tile(registry.module.capitalize(), [Row("This could not be read.")])
                if tile.rows:
                    found.append(tile)
        return found

    def waiting(self) -> list[Row]:
        """What waits for the owner: modules that do not work, and what the others report."""
        found = [
            Row(f"{module.name.capitalize()} does not work", module.error.message, urgent=True)
            for module in self._all
            if module.state is State.FAILED and module.error is not None
        ]
        for registry in self.active:
            for function in registry.waiting:
                try:
                    found += function()
                except Exception as error:
                    log_failure("module.waiting", type(error).__name__)
                    found.append(
                        Row(f"What {registry.module} has for you could not be read.", urgent=True)
                    )
        return found

    def signals(self) -> list[Signal]:
        """What the working modules noticed. Keys get the module's name, so they cannot clash."""
        found: list[Signal] = []
        for registry in self.active:
            for function in registry.signals:
                try:
                    signals = function()
                except Exception as error:
                    log_failure("module.signals", type(error).__name__)
                    continue
                name = registry.module
                found += [
                    replace(
                        item,
                        key=f"{name}.{item.key}",
                        event=f"{name}.{item.event}" if item.event else "",
                    )
                    for item in signals
                ]
        return found

    def events(self) -> dict[str, str]:
        """The kinds of events that schedules can wait for, with what each means."""
        return {
            f"{registry.module}.{name}": text
            for registry in self.active
            for name, text in registry.events.items()
        }

    def shortcuts(self) -> list[tuple[Shortcut, ShortcutSource]]:
        """The names that the owner can use now."""
        found: list[tuple[Shortcut, ShortcutSource]] = []
        for registry in self.active:
            for source in registry.shortcuts:
                try:
                    found += [(shortcut, source) for shortcut in source.read()]
                except Exception as error:
                    log_failure("module.shortcuts", type(error).__name__)
        return found

    def back_up(self) -> str:
        """Copy the database into the backup folder, and return the name of the copy."""
        return back_up(self.database, self.settings.backup_dir, self.clock).name

    def refresh(self) -> None:
        """Load again if another process switched a module or applied migrations."""
        with self._lock:
            version = self._read_version()
            if version != self._version:
                self._version = version
                self._all = self._load()

    def migrate(self) -> list[MigrationResult]:
        """Bring the core and then every module up to date, each in its own transaction.

        If the core fails there is nothing to build on, so that error is raised.
        """
        with self._lock:
            results = [
                MigrationResult("core", migrate(self.database, core_migrations(), self.clock))
            ]
            # A restored or older database may have modules switched off, so look again.
            self._all = self._load()
            for module in self._all:
                if module.state is not State.OFF:
                    results.append(self._migrate_module(module))
            self.refresh()
            return results

    def switch(self, name: str, *, on: bool) -> Module:
        """Switch a module on or off, and remember it. Its data stays as it is."""
        with self._lock:
            if name not in {source.name for source in self._sources}:
                raise PageError("module_unknown", f"There is no module called {name}.")
            self._require_core()
            with self.database.write() as connection:
                connection.execute(
                    "INSERT INTO core_modules (name, enabled) VALUES (?, ?)"
                    " ON CONFLICT (name) DO UPDATE SET enabled = excluded.enabled",
                    (name, int(on)),
                )
            self.refresh()
            return next(module for module in self._all if module.name == name)

    def purgeable(self, name: str) -> list[str]:
        """Return the tables that a purge would delete, or raise why it is not allowed."""
        _refuse_bad_name(name)
        if any(module.name == name and module.state is not State.OFF for module in self._all):
            raise PageError(
                "module_in_use", f"{name} is in use. Run `page module off {name}` first."
            )
        with self.database.read() as connection:
            tables = [table for table in _tables(connection) if owns(name, table)]
        if not tables and name not in self.leftovers():
            raise PageError("module_empty", f"There is no data of {name}.")
        return tables

    def purge(self, name: str) -> None:
        """Delete all data of a module that is off or no longer installed. Cannot be undone."""
        with self._lock:
            self.purgeable(name)
            with self.database.write() as connection:
                connection.execute("PRAGMA defer_foreign_keys = ON")
                with restricted(connection, name):
                    _drop_everything(connection, name)
                connection.execute("DELETE FROM schema_migrations WHERE module = ?", (name,))
            self.refresh()

    def leftovers(self) -> list[str]:
        """Return the names of modules that left data behind but are not installed."""
        installed_names = {source.name for source in self._sources}
        with self.database.read() as connection:
            tables = _tables(connection)
            names = {table.split("_")[0] for table in tables}
            if "schema_migrations" in tables:
                rows = connection.execute("SELECT DISTINCT module FROM schema_migrations")
                names.update(row["module"] for row in rows)
        return sorted(names - installed_names - _RESERVED_NAMES)

    def _owner(self, has: Callable[[Registry], bool]) -> Registry | None:
        for module in self._all:
            if module.registry is not None and has(module.registry):
                if module.error is not None:
                    raise PageError(module.error.code, module.error.message)
                return module.registry
        return None

    def _load(self) -> list[Module]:
        off = self._switched_off()
        loaded: list[Module] = []
        for source in self._sources:
            if source.name in off:
                loaded.append(Module(source.name, State.OFF))
                continue
            module = self._load_one(source, loaded)
            if module.error is not None:
                log_failure("module.load", module.error.code)
            loaded.append(module)
        return loaded

    def _load_one(self, source: ModuleSource, others: Sequence[Module]) -> Module:
        name = source.name
        registry: Registry | None = None
        try:
            _refuse_bad_name(name)
            context = Context(
                self.settings,
                self.clock,
                self.database.for_module(name),
                self.outbox.for_module(name),
                self.sections,
                self.model,
                self.signals,
                self.events,
                lambda: self.sentences,
                self.back_up,
                FAILURES.take,
            )
            staged = Registry(name, context)
            source.load()(staged)
            _refuse_conflicts(staged, others)
            registry = staged
            self._require_migrated(staged)
        except PageError as error:
            return Module(name, State.FAILED, registry, error)
        except (Exception, SystemExit) as error:
            # The type only: exception text can contain private data.
            log_failure(f"module.{name}", type(error).__name__)
            problem = PageError("module_broken", f"{name} cannot start ({type(error).__name__}).")
            return Module(name, State.FAILED, registry, problem)
        return Module(name, State.ON, registry)

    def _require_migrated(self, registry: Registry) -> None:
        with self.database.read() as connection:
            if pending_migrations(connection, registry.migrations):
                raise PageError(
                    "migrations_pending",
                    f"{registry.module} needs a database update. Run `page migrate`.",
                )

    def _migrate_module(self, module: Module) -> MigrationResult:
        if module.registry is None:
            return MigrationResult(module.name, [], module.error)
        try:
            applied = migrate(self.database, module.registry.migrations, self.clock)
        except PageError as error:
            return MigrationResult(module.name, [], error)
        except sqlite3.Error as error:
            problem = PageError("migration_failed", f"It failed ({type(error).__name__}).")
            return MigrationResult(module.name, [], problem)
        return MigrationResult(module.name, applied)

    def _require_core(self) -> None:
        with self.database.read() as connection:
            if pending_migrations(connection, core_migrations()):
                raise PageError(
                    "migrations_pending", "The database needs an update. Run `page migrate`."
                )

    def _switched_off(self) -> set[str]:
        try:
            with self.database.read() as connection:
                rows = connection.execute("SELECT name FROM core_modules WHERE enabled = 0")
                return {row["name"] for row in rows}
        except (PageError, sqlite3.Error):
            # Not set up yet, or damaged. The doctor says which.
            return set()

    def _read_version(self) -> object:
        """Something that changes when another process switches or migrates a module."""
        try:
            with self.database.read() as connection:
                rows = connection.execute(
                    "SELECT module, version, checksum FROM schema_migrations"
                ).fetchall()
        except (PageError, sqlite3.Error):
            return None
        return ({tuple(row) for row in rows}, self._switched_off())


def _refuse_bad_name(name: str) -> None:
    if not _MODULE_NAME.fullmatch(name) or name in _RESERVED_NAMES:
        raise PageError("module_invalid", f"{name} cannot be the name of a module.")


def _refuse_conflicts(registry: Registry, others: Sequence[Module]) -> None:
    """The module that comes later in the list fails, so the earlier one keeps working."""
    for other in others:
        if other.name == registry.module:
            raise PageError("registry_conflict", f"{other.name} is installed twice.")
        if other.registry is None:
            continue
        taken = (
            (registry.tools.keys() & other.registry.tools.keys())
            | (registry.commands.keys() & other.registry.commands.keys())
            | (registry.jobs.keys() & other.registry.jobs.keys())
        )
        if taken:
            raise PageError(
                "registry_conflict", f"{other.name} already uses the name {min(taken)}."
            )
    built_in = registry.commands.keys() & BUILT_IN_COMMANDS
    if built_in:
        raise PageError("registry_conflict", f"The command {min(built_in)} is built in.")


def _tables(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite\\_%'"
        " ESCAPE '\\' ORDER BY name"
    )
    return [row["name"] for row in rows]


def _drop_everything(connection: sqlite3.Connection, module: str) -> None:
    # Views first, then search tables: dropping one of those also drops its helper tables.
    kinds = (
        ("VIEW", "type = 'view'"),
        ("TABLE", "type = 'table' AND sql LIKE 'CREATE VIRTUAL%'"),
        ("TABLE", "type = 'table'"),
    )
    for kind, condition in kinds:
        rows = connection.execute(f"SELECT name FROM sqlite_master WHERE {condition}")  # noqa: S608
        for name in [row["name"] for row in rows if owns(module, row["name"])]:
            connection.execute(f'DROP {kind} "{name}"')
