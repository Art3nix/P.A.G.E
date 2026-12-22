import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from fakes import FakeClock

from page.core import db
from page.core.db import Database
from page.core.errors import PageError
from page.core.migrations import Migration, migrate, pending_migrations

FIRST = Migration("notes", 1, "create", "CREATE TABLE notes_all (text TEXT NOT NULL) STRICT;")
SECOND = Migration("notes", 2, "add_tag", "ALTER TABLE notes_all ADD COLUMN tag TEXT;")

WRITER = """
import sys
from pathlib import Path
from page.core.db import Database
for number in range(100):
    with Database(Path(sys.argv[1])).write() as connection:
        count = connection.execute("SELECT count(*) FROM notes_all").fetchone()[0]
        connection.execute("INSERT INTO notes_all (text) VALUES (?)", (str(count),))
"""


def count(database: Database, table: str) -> int:
    with database.read() as connection:
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608


def test_files_are_private(database: Database, clock: FakeClock) -> None:
    migrate(database, [FIRST], clock)
    with database.write() as connection:
        connection.execute("INSERT INTO notes_all VALUES ('x')")
        files = list(database.path.parent.iterdir())
        assert len(files) == 3
        assert all(stat.S_IMODE(file.stat().st_mode) == 0o600 for file in files)
    assert stat.S_IMODE(database.path.parent.stat().st_mode) == 0o700


def test_a_failed_write_saves_nothing(database: Database, clock: FakeClock) -> None:
    migrate(database, [FIRST], clock)
    with pytest.raises(RuntimeError), database.write() as connection:
        connection.execute("INSERT INTO notes_all VALUES ('x')")
        raise RuntimeError
    assert count(database, "notes_all") == 0


def test_two_processes_writing_at_once_lose_nothing(database: Database, clock: FakeClock) -> None:
    migrate(database, [FIRST], clock)
    writers = [
        subprocess.Popen([sys.executable, "-c", WRITER, str(database.path)]) for _ in range(2)
    ]
    assert [writer.wait(timeout=60) for writer in writers] == [0, 0]
    with database.read() as connection:
        rows = connection.execute("SELECT text FROM notes_all ORDER BY rowid").fetchall()
    # Each write saw every earlier one, so none was based on stale data.
    assert [row["text"] for row in rows] == [str(number) for number in range(200)]


def test_a_locked_database_gives_a_clear_error(
    database: Database, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate(database, [FIRST], clock)
    monkeypatch.setattr(db, "BUSY_TIMEOUT_SECONDS", 0.05)
    with database.write(), pytest.raises(PageError) as caught, database.write():
        pass
    assert caught.value.code == "database_busy"


def test_migrations_apply_once_and_in_steps(database: Database, clock: FakeClock) -> None:
    assert migrate(database, [FIRST], clock) == [FIRST]
    assert migrate(database, [FIRST, SECOND], clock) == [SECOND]
    assert migrate(database, [FIRST, SECOND], clock) == []


def test_a_failed_migration_changes_nothing(database: Database, clock: FakeClock) -> None:
    broken = Migration("notes", 2, "broken", "CREATE TABLE notes_extra (x TEXT); SELECT nonsense;")
    with pytest.raises(PageError) as caught:
        migrate(database, [FIRST, broken], clock)
    assert caught.value.code == "migration_failed"
    with database.read() as connection:
        assert connection.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0


@pytest.mark.parametrize("sql", ["COMMIT;", "-- sneaky\nbegin;", "CREATE TABLE x (y TEXT)"])
def test_unsafe_migrations_are_refused(database: Database, clock: FakeClock, sql: str) -> None:
    with pytest.raises(PageError) as caught:
        migrate(database, [Migration("notes", 1, "bad", sql)], clock)
    assert caught.value.code == "migration_invalid"


def test_triggers_are_kept_whole(database: Database, clock: FakeClock) -> None:
    trigger = Migration(
        "notes",
        2,
        "trigger",
        "CREATE TRIGGER notes_copy AFTER INSERT ON notes_all WHEN new.text = 'a;b' BEGIN\n"
        "  INSERT INTO notes_all VALUES ('copied;');\nEND;",
    )
    migrate(database, [FIRST, trigger], clock)
    with database.write() as connection:
        connection.execute("INSERT INTO notes_all VALUES ('a;b')")
    assert count(database, "notes_all") == 2


def test_an_edited_migration_is_refused(database: Database, clock: FakeClock) -> None:
    migrate(database, [FIRST], clock)
    edited = Migration(FIRST.module, FIRST.version, FIRST.name, FIRST.sql + " ")
    with database.read() as connection, pytest.raises(PageError) as caught:
        pending_migrations(connection, [edited])
    assert caught.value.code == "migration_changed"


def test_a_newer_database_is_refused(database: Database, clock: FakeClock) -> None:
    migrate(database, [FIRST, SECOND], clock)
    with pytest.raises(PageError) as caught:
        migrate(database, [FIRST], clock)
    assert caught.value.code == "database_newer"


def test_a_missing_database_is_not_created_by_reading(tmp_path: Path) -> None:
    database = Database(tmp_path / "missing.sqlite3")
    with pytest.raises(PageError), database.read():
        pass
    assert not database.path.exists()


def sealed(database: Database, clock: FakeClock) -> Database:
    """Two modules with a table each. Returns the database as `notes` sees it."""
    other = Migration("other", 1, "create", "CREATE TABLE other_all (secret TEXT) STRICT;")
    migrate(database, [FIRST], clock)
    migrate(database, [other], clock)
    return database.for_module("notes")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT secret FROM other_all",
        "SELECT count(*) FROM other_all",
        "SELECT text FROM notes_all WHERE text IN (SELECT secret FROM other_all)",
        "INSERT INTO other_all VALUES ('x')",
        "UPDATE other_all SET secret = 'x'",
        "DELETE FROM other_all",
        "DROP TABLE other_all",
        "ALTER TABLE other_all ADD COLUMN x TEXT",
        "CREATE TABLE unprefixed (x TEXT)",
        "CREATE INDEX notes_index ON other_all (secret)",
        "CREATE TRIGGER notes_spy AFTER INSERT ON other_all BEGIN DELETE FROM notes_all; END",
        "DELETE FROM schema_migrations",
        "ATTACH DATABASE ':memory:' AS elsewhere",
        "PRAGMA writable_schema = ON",
        "PRAGMA foreign_keys = OFF",
    ],
)
def test_a_module_cannot_touch_anything_else(
    database: Database, clock: FakeClock, sql: str
) -> None:
    notes = sealed(database, clock)
    with pytest.raises(sqlite3.DatabaseError), notes.write() as connection:
        connection.execute(sql)
    assert count(database, "other_all") == 0


def test_a_module_can_use_all_of_sql_on_its_own_tables(
    database: Database, clock: FakeClock
) -> None:
    notes = sealed(database, clock)
    search = Migration(
        "notes",
        2,
        "search",
        "CREATE VIRTUAL TABLE notes_search USING fts5(text);\n"
        "CREATE VIEW notes_view AS SELECT text FROM notes_all;\n"
        "ALTER TABLE notes_all RENAME TO notes_kept;",
    )
    migrate(database, [FIRST, search], clock)
    with notes.write() as connection:
        connection.execute("INSERT INTO notes_kept VALUES ('blue tea')")
        connection.execute("INSERT INTO notes_search SELECT text FROM notes_view")
    with notes.read() as connection:
        found = connection.execute(
            "WITH hits AS (SELECT text FROM notes_search WHERE notes_search MATCH 'tea')"
            " SELECT count(*) FROM hits JOIN notes_kept USING (text)"
        ).fetchone()
        assert found[0] == 1


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE other_all;",
        "INSERT INTO other_all VALUES ('x');",
        "CREATE TABLE unprefixed (x TEXT);",
        "ALTER TABLE notes_all RENAME TO other_new;",
    ],
)
def test_a_migration_cannot_leave_its_own_module(
    database: Database, clock: FakeClock, sql: str
) -> None:
    sealed(database, clock)
    with pytest.raises(PageError):
        migrate(database, [FIRST, Migration("notes", 2, "escape", sql)], clock)
    assert count(database, "other_all") == 0
    assert count(database, "notes_all") == 0
