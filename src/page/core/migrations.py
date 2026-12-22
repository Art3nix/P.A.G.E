"""Versioned SQL migrations.

Each module numbers its own files: 0001_create.sql, 0002_add_column.sql, and so on. An applied file
is recorded with its checksum, and P.A.G.E refuses to continue if that file changes later.

Modules are migrated one at a time, each in its own transaction and locked to its own tables. A
broken migration therefore stops only its own module.
"""

import hashlib
import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from importlib.resources.abc import Traversable

from page.core.clock import to_storage
from page.core.db import Database, owns, restricted
from page.core.errors import PageError
from page.core.ports import Clock

_FILE_NAME = re.compile(r"(\d{4})_([a-z0-9_]+)\.sql")
_LEADING_COMMENTS = re.compile(r"\A(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?\*/)*", re.DOTALL)
_TRANSACTION_CONTROL = re.compile(
    r"(?:BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE)\b", re.IGNORECASE
)
_CREATE_HISTORY = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    module TEXT NOT NULL,
    version INTEGER NOT NULL,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    PRIMARY KEY (module, version)
) STRICT
"""


@dataclass(frozen=True)
class Migration:
    module: str
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()

    @property
    def label(self) -> str:
        return f"{self.module} {self.version:04d}_{self.name}"


def load_migrations(module: str, folder: Traversable) -> list[Migration]:
    """Read a module's migration files. Versions must be 1, 2, 3 and so on, without gaps."""
    found: list[Migration] = []
    for file in folder.iterdir():
        if not file.name.endswith(".sql"):
            continue
        match = _FILE_NAME.fullmatch(file.name)
        if match is None:
            raise PageError("migration_invalid", f"Bad migration file name: {file.name}")
        # Normalised, so the checksum is the same whatever line endings Git checks out.
        sql = file.read_text(encoding="utf-8").replace("\r\n", "\n")
        found.append(Migration(module, int(match[1]), match[2], sql))
    found.sort(key=lambda migration: migration.version)
    if [migration.version for migration in found] != list(range(1, len(found) + 1)):
        raise PageError("migration_invalid", f"Migration numbers of {module} have gaps or repeats.")
    return found


def pending_migrations(
    connection: sqlite3.Connection, migrations: Iterable[Migration]
) -> list[Migration]:
    """Return what is not applied yet, after checking that history matches the code.

    Pass the migrations of one module at a time, so that a problem is reported for that module only.
    """
    history_exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    applied: dict[tuple[str, int], str] = {}
    if history_exists:
        rows = connection.execute("SELECT module, version, checksum FROM schema_migrations")
        applied = {(row["module"], row["version"]): row["checksum"] for row in rows}

    pending: list[Migration] = []
    known: dict[str, int] = {}
    for migration in migrations:
        known[migration.module] = max(known.get(migration.module, 0), migration.version)
        checksum = applied.get((migration.module, migration.version))
        if checksum is None:
            pending.append(migration)
        elif checksum != migration.checksum:
            raise PageError(
                "migration_changed",
                f"Migration {migration.label} was edited after it was applied. "
                "Restore the file and add a new migration instead.",
            )
    for module, version in applied:
        if module in known and version > known[module]:
            raise PageError(
                "database_newer",
                f"The database has a newer version of {module} than this code. Update P.A.G.E.",
            )
    return pending


def migrate(database: Database, migrations: Sequence[Migration], clock: Clock) -> list[Migration]:
    """Apply one module's pending migrations in one transaction, so a failure changes nothing."""
    database.create()
    with database.write() as connection:
        pending = pending_migrations(connection, migrations)
        connection.execute(_CREATE_HISTORY)
        for migration in pending:
            _apply(connection, migration)
            connection.execute(
                "INSERT INTO schema_migrations (module, version, name, checksum, applied_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    migration.module,
                    migration.version,
                    migration.name,
                    migration.checksum,
                    to_storage(clock.now()),
                ),
            )
    return pending


def _apply(connection: sqlite3.Connection, migration: Migration) -> None:
    outside = _structure_outside(connection, migration.module)
    # Not executescript(): it commits first, which would break the all-or-nothing transaction.
    for statement in _split_statements(migration):
        if _TRANSACTION_CONTROL.match(statement):
            raise PageError(
                "migration_invalid", f"Migration {migration.label} must not control transactions."
            )
        try:
            with restricted(connection, migration.module):
                connection.execute(statement)
        except sqlite3.Error as error:
            raise PageError(
                "migration_failed", f"Migration {migration.label} failed: {error}. Nothing changed."
            ) from None
    # Renaming a table is the one change that could still leave the module's own names.
    if _structure_outside(connection, migration.module) != outside:
        raise PageError(
            "migration_invalid",
            f"Migration {migration.label} changes something outside {migration.module}.",
        )


def _structure_outside(connection: sqlite3.Connection, module: str) -> set[tuple[str, str]]:
    rows = connection.execute("SELECT name, coalesce(sql, '') FROM sqlite_master")
    return {
        (name, sql)
        for name, sql in rows
        if not owns(module, name) and not name.startswith("sqlite_")
    }


def _split_statements(migration: Migration) -> list[str]:
    statements: list[str] = []
    current = ""
    for part in re.split(r"(?<=;)", migration.sql):
        current += part
        if sqlite3.complete_statement(current):
            statements.append(_LEADING_COMMENTS.sub("", current))
            current = ""
    if _LEADING_COMMENTS.sub("", current):
        raise PageError(
            "migration_invalid", f"Migration {migration.label} does not end with a semicolon."
        )
    return statements
