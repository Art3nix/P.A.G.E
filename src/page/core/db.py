"""SQLite access. Several processes may share the database, so writers wait for each other.

All modules share one file, but each gets a connection that is locked to its own tables: those whose
names start with the module's name, such as `focus_sessions` for `focus`. SQLite itself refuses
anything else, so a mistake in one module cannot damage another.
"""

import os
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Self

from page.core.errors import PageError

BUSY_TIMEOUT_SECONDS = 10

# Actions whose first argument, or first and second, name what they touch.
_TOUCHES_FIRST = {
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_INSERT,
    sqlite3.SQLITE_UPDATE,
    sqlite3.SQLITE_DELETE,
    sqlite3.SQLITE_CREATE_TABLE,
    sqlite3.SQLITE_DROP_TABLE,
    sqlite3.SQLITE_CREATE_VIEW,
    sqlite3.SQLITE_DROP_VIEW,
    sqlite3.SQLITE_CREATE_VTABLE,
    sqlite3.SQLITE_DROP_VTABLE,
}
_TOUCHES_BOTH = {
    sqlite3.SQLITE_CREATE_INDEX,
    sqlite3.SQLITE_DROP_INDEX,
    sqlite3.SQLITE_CREATE_TRIGGER,
    sqlite3.SQLITE_DROP_TRIGGER,
}
_HARMLESS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
    sqlite3.SQLITE_TRANSACTION,
    sqlite3.SQLITE_SAVEPOINT,
    sqlite3.SQLITE_REINDEX,
}


def owns(module: str, name: str) -> bool:
    """Whether a table or index belongs to a module, judged by its name."""
    return name.startswith(f"{module}_")


@contextmanager
def restricted(connection: sqlite3.Connection, module: str) -> Generator[None]:
    """Lock a connection to one module's tables for a while."""
    _restrict(connection, module)
    try:
        yield
    finally:
        connection.set_authorizer(None)


def _restrict(connection: sqlite3.Connection, module: str) -> None:
    def allowed(name: str | None) -> bool:
        # SQLite keeps its own notes in tables called sqlite_*, and guards them itself.
        return name is not None and (owns(module, name) or name.startswith("sqlite_"))

    def allowed_pragma(name: str | None, value: str | None) -> bool:
        # Full-text search uses the first, and adding a column the second. They change nothing.
        return name == "data_version" or (name == "quick_check" and allowed(value))

    def decide(
        action: int, first: str | None, second: str | None, _database: str | None, _by: str | None
    ) -> int:
        if action in _HARMLESS:
            fine = True
        elif action in _TOUCHES_FIRST:
            fine = allowed(first) or first == "pragma_quick_check"
        elif action in _TOUCHES_BOTH:
            fine = allowed(first) and allowed(second)
        elif action == sqlite3.SQLITE_ALTER_TABLE:
            fine = allowed(second)
        else:
            # Other settings, and other files, are off limits.
            fine = action == sqlite3.SQLITE_PRAGMA and allowed_pragma(first, second)
        return sqlite3.SQLITE_OK if fine else sqlite3.SQLITE_DENY

    connection.set_authorizer(decide)


class Database:
    def __init__(self, path: Path, module: str | None = None) -> None:
        self.path = path
        self._module = module

    def for_module(self, module: str) -> Self:
        """The same file, but locked to the tables of one module."""
        return type(self)(self.path, module)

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
        with closing(self._open(read_only=True)) as connection:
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

    def _open(self, *, read_only: bool = False) -> sqlite3.Connection:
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
        if read_only:
            connection.execute("PRAGMA query_only = ON")
        if self._module is not None:
            _restrict(connection, self._module)
        return connection
