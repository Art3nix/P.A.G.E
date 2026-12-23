"""The only code that reads or writes the machine table."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.machine.models import Watch, WatchJob

_MOMENTS = ("first_at", "changed_at", "finished_at")


class SqliteWatches:
    def __init__(self, database: Database) -> None:
        self._database = database

    def all(self) -> list[Watch]:
        with self._database.read() as connection:
            return [
                _watch(row)
                for row in connection.execute("SELECT * FROM machine_watches ORDER BY id")
            ]

    def add(self, request: WatchJob) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "INSERT INTO machine_watches (name, file, pattern, total, done)"
                " VALUES (:name, :file, :pattern, :total, :done) ON CONFLICT (name) DO NOTHING",
                request.model_dump(),
            )
            return cursor.rowcount == 1

    def save(self, watch: Watch) -> None:
        values = watch.model_dump() | {name: _store(getattr(watch, name)) for name in _MOMENTS}
        with self._database.write() as connection:
            connection.execute(
                "UPDATE machine_watches SET first_value = :first_value, first_at = :first_at,"
                " value = :value, changed_at = :changed_at, finished_at = :finished_at"
                " WHERE id = :id",
                values,
            )

    def remove(self, name: str) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute("DELETE FROM machine_watches WHERE name = ?", (name,))
            return cursor.rowcount == 1


def _watch(row: sqlite3.Row) -> Watch:
    values = dict(row)
    return Watch.model_validate(values | {name: _load(values[name]) for name in _MOMENTS})


def _store(moment: datetime | None) -> str | None:
    return None if moment is None else to_storage(moment)


def _load(text: str | None) -> datetime | None:
    return None if text is None else from_storage(text)
