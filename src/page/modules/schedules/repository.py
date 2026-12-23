"""The only code that reads or writes the schedules tables."""

import sqlite3
from collections.abc import Iterable
from datetime import datetime, time

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.schedules.models import Every, Schedule


class SqliteSchedules:
    def __init__(self, database: Database) -> None:
        self._database = database

    def all(self) -> list[Schedule]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM schedules_items ORDER BY id")
            return [_schedule(row) for row in rows]

    def add(self, schedule: Schedule, seen: Iterable[str], now: datetime) -> Schedule:
        with self._database.write() as connection:
            row = connection.execute(
                "INSERT INTO schedules_items"
                " (sentence, every, at, event, about, next_at, private, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING *",
                (
                    schedule.sentence,
                    schedule.every,
                    None if schedule.at is None else f"{schedule.at:%H:%M}",
                    schedule.event,
                    schedule.about,
                    _store(schedule.next_at),
                    int(schedule.private),
                    to_storage(now),
                ),
            ).fetchone()
            _see(connection, row["id"], seen, now)
            return _schedule(row)

    def change(self, old: Schedule, new: Schedule) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "UPDATE schedules_items SET next_at = ?, paused = ?"
                " WHERE id = ? AND next_at IS ? AND paused = ?",
                (
                    _store(new.next_at),
                    int(new.paused),
                    old.id,
                    _store(old.next_at),
                    int(old.paused),
                ),
            )
            return cursor.rowcount == 1

    def unseen(self, schedule_id: int, keys: Iterable[str]) -> set[str]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT key FROM schedules_seen WHERE schedule_id = ?", (schedule_id,)
            )
            return set(keys) - {row["key"] for row in rows}

    def see(
        self, schedule_id: int, keys: Iterable[str], now: datetime, forget_before: datetime
    ) -> None:
        with self._database.write() as connection:
            exists = connection.execute(
                "SELECT 1 FROM schedules_items WHERE id = ?", (schedule_id,)
            ).fetchone()
            if exists:  # It may have been deleted a moment ago.
                _see(connection, schedule_id, keys, now)
            connection.execute(
                "DELETE FROM schedules_seen WHERE seen_at < ?", (to_storage(forget_before),)
            )

    def delete(self, schedule_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM schedules_items WHERE id = ?", (schedule_id,))


def _see(
    connection: sqlite3.Connection, schedule_id: int, keys: Iterable[str], now: datetime
) -> None:
    # An event that is still there counts as seen today, so it is not forgotten and run again.
    connection.executemany(
        "INSERT INTO schedules_seen (schedule_id, key, seen_at) VALUES (?, ?, ?)"
        " ON CONFLICT (schedule_id, key) DO UPDATE SET seen_at = excluded.seen_at",
        [(schedule_id, key, to_storage(now)) for key in keys],
    )


def _schedule(row: sqlite3.Row) -> Schedule:
    return Schedule(
        id=row["id"],
        sentence=row["sentence"],
        every=None if row["every"] is None else Every(row["every"]),
        at=None if row["at"] is None else time.fromisoformat(row["at"]),
        event=row["event"],
        about=row["about"],
        next_at=None if row["next_at"] is None else from_storage(row["next_at"]),
        paused=bool(row["paused"]),
        private=bool(row["private"]),
    )


def _store(moment: datetime | None) -> str | None:
    return None if moment is None else to_storage(moment)
