"""Backup and restore of the database."""

import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from page.core.db import Database
from page.core.errors import PageError
from page.core.ports import Clock


def back_up(database: Database, folder: Path, clock: Clock) -> Path:
    """Copy the live database into one new file. Safe while other processes are writing."""
    target = folder / f"page-{clock.now():%Y%m%dT%H%M%S%fZ}.sqlite3"
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with database.read() as source:
            _publish(source, target)
    except FileExistsError:
        raise PageError("backup_exists", f"{target} already exists.") from None
    except (OSError, sqlite3.Error):
        raise PageError("backup_failed", f"Could not write a backup to {folder}.") from None
    return target


def restore(backup: Path, target: Path) -> None:
    """Put a verified backup in place of a missing database. Never overwrites one."""
    leftovers = [target.with_name(target.name + suffix) for suffix in ("", "-wal", "-shm")]
    existing = next((path for path in leftovers if path.exists()), None)
    if existing is not None:
        raise PageError(
            "restore_target_exists",
            f"{existing} already exists. Restore into an empty folder, or move that file away.",
        )
    if not backup.is_file():
        raise PageError("backup_missing", f"There is no backup file at {backup}.")
    try:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(f"{backup.resolve().as_uri()}?mode=ro", uri=True)) as source:
            _publish(source, target)
    except FileExistsError:
        raise PageError("restore_target_exists", f"{target} already exists.") from None
    except (OSError, sqlite3.Error):
        raise PageError(
            "restore_failed", f"{backup} could not be restored. It may be damaged."
        ) from None


def _publish(source: sqlite3.Connection, target: Path) -> None:
    """Copy to a private temporary file, verify it, and only then give it its final name."""
    descriptor, name = tempfile.mkstemp(dir=target.parent, prefix=".page-", suffix=".tmp")
    os.close(descriptor)
    temporary = Path(name)
    try:
        with closing(sqlite3.connect(temporary, isolation_level=None)) as copy:
            source.backup(copy)
            # One self-contained file: no separate WAL to lose.
            copy.execute("PRAGMA journal_mode = DELETE")
            _verify(copy)
        with temporary.open("rb") as file:
            os.fsync(file.fileno())
        # A hard link, unlike a rename, fails if the target has appeared in the meantime.
        os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _verify(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise sqlite3.DatabaseError("integrity check failed")
    is_ours = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    if not is_ours:
        raise PageError("backup_invalid", "This file is not a P.A.G.E database.")
