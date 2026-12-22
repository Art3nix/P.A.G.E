"""Read-only health checks. The doctor reports problems and never repairs them."""

import sqlite3
import stat
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from page.core.db import Database
from page.core.errors import PageError
from page.core.migrations import pending_migrations
from page.core.modules import Module, Modules, State, core_migrations


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def examine(modules: Modules) -> list[Check]:
    """Check everything. A failed module is one failed check and hides nothing else."""
    database = modules.database
    checks = [
        _run("sqlite", _check_sqlite),
        _run("data folder", lambda: _check_private(database.path.parent, "folder")),
        _run("database file", lambda: _check_private(database.path, "file")),
    ]
    if checks[-1].ok:
        checks.append(_run("database content", lambda: _check_content(database)))
        checks.append(_run("migrations", lambda: _check_migrations(database)))
    checks += [_check_module(module) for module in modules.all]
    if database.path.is_file():
        checks.append(_run("leftover data", lambda: _check_leftovers(modules)))
    return checks


def _run(name: str, check: Callable[[], str]) -> Check:
    try:
        return Check(name, True, check())
    except PageError as error:
        return Check(name, False, error.message)
    except (OSError, sqlite3.Error) as error:
        return Check(name, False, f"check failed ({type(error).__name__})")


def _check_sqlite() -> str:
    with closing(sqlite3.connect(":memory:")) as connection:
        try:
            connection.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
        except sqlite3.OperationalError:
            raise PageError("fts5_missing", "SQLite has no FTS5 full-text search") from None
    return f"{sqlite3.sqlite_version} with FTS5"


def _check_private(path: Path, kind: str) -> str:
    if not path.exists():
        raise PageError("not_set_up", f"{path} does not exist; run `page migrate`")
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        mode = "700" if kind == "folder" else "600"
        raise PageError("not_private", f"other users can access {path}; run `chmod {mode}` on it")
    return f"{path} is private"


def _check_content(database: Database) -> str:
    with database.read() as connection:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise PageError("database_damaged", "the database is damaged; restore a backup")
        if connection.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
            raise PageError("not_wal", "WAL mode is off; run `page migrate`")
    return "intact, WAL mode"


def _check_migrations(database: Database) -> str:
    with database.read() as connection:
        pending = pending_migrations(connection, core_migrations())
    if pending:
        raise PageError("migrations_pending", f"{len(pending)} pending; run `page migrate`")
    return "the core is up to date"


def _check_module(module: Module) -> Check:
    detail = module.error.message if module.error else module.state.value
    return Check(f"module {module.name}", module.state is not State.FAILED, detail)


def _check_leftovers(modules: Modules) -> str:
    names = modules.leftovers()
    if not names:
        return "none"
    return (
        f"{', '.join(names)} left data behind and is not installed. "
        "Harmless; `page module purge` deletes it"
    )
