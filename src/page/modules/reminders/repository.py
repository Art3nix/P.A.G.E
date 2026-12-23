"""The only code that reads or writes the reminders table."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.reminders.models import AddReminder, Reminder, Repeat


class SqliteReminders:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(
        self, request: AddReminder, due: datetime | None, local: datetime | None, now: datetime
    ) -> Reminder:
        with self._database.write() as connection:
            row = connection.execute(
                "SELECT * FROM reminders_items WHERE request_key = ?", (request.request_key,)
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "INSERT INTO reminders_items"
                    " (text, due_at, repeat, starts_local, private, created_at, request_key)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *",
                    (
                        request.text,
                        _store(due),
                        request.repeat.value,
                        None if local is None else local.isoformat(),
                        int(request.private),
                        to_storage(now),
                        request.request_key,
                    ),
                ).fetchone()
            return _reminder(row)

    def get(self, reminder_id: int) -> Reminder | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM reminders_items WHERE id = ?", (reminder_id,)
            ).fetchone()
            return None if row is None else _reminder(row)

    def open(self) -> list[Reminder]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM reminders_items WHERE done_at IS NULL"
                " ORDER BY due_at IS NULL, due_at, id"
            )
            return [_reminder(row) for row in rows]

    def replace(self, old: Reminder, new: Reminder) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "UPDATE reminders_items"
                " SET due_at = ?, starts_local = ?, sent_for = ?, done_at = ?"
                " WHERE id = ? AND due_at IS ? AND sent_for IS ? AND done_at IS ?",
                (
                    _store(new.due_at),
                    None if new.starts_local is None else new.starts_local.isoformat(),
                    _store(new.sent_for),
                    _store(new.done_at),
                    old.id,
                    _store(old.due_at),
                    _store(old.sent_for),
                    _store(old.done_at),
                ),
            )
            return cursor.rowcount == 1

    def delete(self, reminder_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM reminders_items WHERE id = ?", (reminder_id,))


def _reminder(row: sqlite3.Row) -> Reminder:
    local = row["starts_local"]
    return Reminder(
        id=row["id"],
        text=row["text"],
        due_at=_load(row["due_at"]),
        repeat=Repeat(row["repeat"]),
        starts_local=None if local is None else datetime.fromisoformat(local),
        sent_for=_load(row["sent_for"]),
        private=bool(row["private"]),
        created_at=from_storage(row["created_at"]),
        done_at=_load(row["done_at"]),
    )


def _store(moment: datetime | None) -> str | None:
    return None if moment is None else to_storage(moment)


def _load(text: str | None) -> datetime | None:
    return None if text is None else from_storage(text)
