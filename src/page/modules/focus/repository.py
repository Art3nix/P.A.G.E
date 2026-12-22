"""The only code that reads or writes the focus tables."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.focus.models import Session, Status


class SqliteSessions:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(
        self, task: str, planned: int, now: datetime, request_key: str | None
    ) -> Session | None:
        with self._database.write() as connection:
            # The same request can arrive twice at once, so look again now that nobody else writes.
            if request_key is not None:
                earlier = _one(connection, "request_key = ?", request_key)
                if earlier is not None:
                    return earlier
            if _one(connection, "status <> 'finished'") is not None:
                return None
            cursor = connection.execute(
                "INSERT INTO focus_sessions"
                " (task, planned_seconds, status, started_at, resumed_at, request_key)"
                " VALUES (?, ?, 'running', ?, ?, ?)",
                (task, planned, to_storage(now), to_storage(now), request_key),
            )
            return _one(connection, "id = ?", cursor.lastrowid)

    def replace(self, old: Session, new: Session) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "UPDATE focus_sessions"
                " SET status = ?, worked_seconds = ?, resumed_at = ?, finished_at = ?"
                " WHERE id = ? AND status = ? AND worked_seconds = ? AND resumed_at IS ?",
                (
                    new.status.value,
                    new.worked_seconds,
                    _store(new.resumed_at),
                    _store(new.finished_at),
                    old.id,
                    old.status.value,
                    old.worked_seconds,
                    _store(old.resumed_at),
                ),
            )
            return cursor.rowcount == 1

    def get(self, session_id: int) -> Session | None:
        with self._database.read() as connection:
            return _one(connection, "id = ?", session_id)

    def by_request(self, request_key: str) -> Session | None:
        with self._database.read() as connection:
            return _one(connection, "request_key = ?", request_key)

    def open(self) -> Session | None:
        with self._database.read() as connection:
            return _one(connection, "status <> 'finished'")

    def started_between(self, start: datetime, end: datetime) -> list[Session]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM focus_sessions WHERE started_at >= ? AND started_at < ?"
                " ORDER BY started_at DESC, id DESC",
                (to_storage(start), to_storage(end)),
            )
            return [_session(row) for row in rows]

    def delete(self, session_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM focus_sessions WHERE id = ?", (session_id,))


def _one(connection: sqlite3.Connection, condition: str, *values: object) -> Session | None:
    row = connection.execute(
        f"SELECT * FROM focus_sessions WHERE {condition}",  # noqa: S608 - only fixed text above
        values,
    ).fetchone()
    return None if row is None else _session(row)


def _session(row: sqlite3.Row) -> Session:
    return Session(
        id=row["id"],
        task=row["task"],
        planned_seconds=row["planned_seconds"],
        status=Status(row["status"]),
        started_at=from_storage(row["started_at"]),
        worked_seconds=row["worked_seconds"],
        resumed_at=_load(row["resumed_at"]),
        finished_at=_load(row["finished_at"]),
    )


def _store(moment: datetime | None) -> str | None:
    return None if moment is None else to_storage(moment)


def _load(text: str | None) -> datetime | None:
    return None if text is None else from_storage(text)
