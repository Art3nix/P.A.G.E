"""SQLite access. Two processes share the database, so writers wait for each other."""

import os
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path

from page.core.errors import PageError

BUSY_TIMEOUT_SECONDS = 10


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def create(self) -> None:
        """Create the folder and an empty database, both private to this user. Safe to repeat."""
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # SQLite copies the file's permissions to its WAL files, so set them before first use.
            os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
            with closing(self._open()) as connection:
                connection.execute("PRAGMA journal_mode = WAL")
        except (OSError, sqlite3.Error):
            raise PageError(
                "database_unavailable", f"Cannot create the database at {self.path}."
            ) from None

    @contextmanager
    def read(self) -> Generator[sqlite3.Connection]:
        """A connection that cannot write."""
        with closing(self._open()) as connection:
            connection.execute("PRAGMA query_only = ON")
            yield connection

    @contextmanager
    def write(self) -> Generator[sqlite3.Connection]:
        """One transaction: everything inside is saved, or nothing is.

        The write lock is taken at the start. That way two writers queue up instead of failing
        halfway.
        """
        with closing(self._open()) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                raise PageError(
                    "database_busy", "The database is busy. Nothing was saved; try again."
                ) from None
            try:
                yield connection
            except BaseException:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")

    def _open(self) -> sqlite3.Connection:
        if not self.path.is_file():
            raise PageError("database_missing", "There is no database yet. Run `page migrate`.")
        connection = sqlite3.connect(
            f"{self.path.as_uri()}?mode=rw",
            uri=True,
            timeout=BUSY_TIMEOUT_SECONDS,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection
