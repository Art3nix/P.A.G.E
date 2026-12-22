"""Read-only health checks. The doctor reports problems and never repairs them."""

import sqlite3
import stat
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from page.core.db import Database
from page.core.errors import PageError
from page.core.migrations import Migration, pending_migrations


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def examine(database: Database, migrations: Sequence[Migration]) -> list[Check]:
    checks = [
        _run("sqlite", _check_sqlite),
        _run("data folder", lambda: _check_private(database.path.parent, "folder")),
        _run("database file", lambda: _check_private(database.path, "file")),
    ]
    if checks[-1].ok:
        checks.append(_run("database content", lambda: _check_content(database)))
        checks.append(_run("migrations", lambda: _check_migrations(database, migrations)))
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


def _check_migrations(database: Database, migrations: Sequence[Migration]) -> str:
    with database.read() as connection:
        pending = pending_migrations(connection, migrations)
    if pending:
        raise PageError("migrations_pending", f"{len(pending)} pending; run `page migrate`")
    return "up to date"
