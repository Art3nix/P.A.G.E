"""The only code that reads or writes the brainstorm tables."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.brainstorm.models import Session, StartSession


class SqliteSessions:
    def __init__(self, database: Database) -> None:
        self._database = database

    def start(self, request: StartSession, now: datetime) -> Session:
        with self._database.write() as connection:
            row = connection.execute(
                "SELECT * FROM brainstorm_sessions WHERE request_key = ?", (request.request_key,)
            ).fetchone()
            if row is None:
                _leave(connection)
                row = connection.execute(
                    "INSERT INTO brainstorm_sessions"
                    " (topic, private, active, started_at, touched_at, request_key)"
                    " VALUES (?, ?, 1, ?, ?, ?) RETURNING *",
                    (
                        request.topic,
                        int(request.private),
                        to_storage(now),
                        to_storage(now),
                        request.request_key,
                    ),
                ).fetchone()
            return _session(connection, row)

    def get(self, session_id: int) -> Session | None:
        return self._one("id = ?", session_id)

    def active(self) -> Session | None:
        return self._one("active = 1")

    def recent(self, limit: int) -> list[Session]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM brainstorm_sessions ORDER BY touched_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [_session(connection, row) for row in rows]

    def activate(self, session_id: int | None, now: datetime) -> None:
        with self._database.write() as connection:
            _leave(connection)
            connection.execute(
                "UPDATE brainstorm_sessions SET active = 1, touched_at = ? WHERE id = ?",
                (to_storage(now), session_id),
            )

    def touch(self, session_id: int, now: datetime, *, private: bool) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE brainstorm_sessions SET touched_at = ?, private = max(private, ?)"
                " WHERE id = ?",
                (to_storage(now), int(private), session_id),
            )

    def add_note(
        self, session_id: int, kind: str, text: str, request_key: str | None, now: datetime
    ) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO brainstorm_notes (session_id, kind, text, created_at, request_key)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT (request_key) DO NOTHING",
                (session_id, kind, text, to_storage(now), request_key),
            )

    def delete(self, session_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM brainstorm_sessions WHERE id = ?", (session_id,))

    def _one(self, condition: str, *values: object) -> Session | None:
        with self._database.read() as connection:
            row = connection.execute(
                f"SELECT * FROM brainstorm_sessions WHERE {condition}",  # noqa: S608 - fixed text
                values,
            ).fetchone()
            return None if row is None else _session(connection, row)


def _leave(connection: sqlite3.Connection) -> None:
    connection.execute("UPDATE brainstorm_sessions SET active = 0 WHERE active = 1")


def _session(connection: sqlite3.Connection, row: sqlite3.Row) -> Session:
    notes = connection.execute(
        "SELECT kind, text FROM brainstorm_notes WHERE session_id = ? ORDER BY id", (row["id"],)
    )
    return Session(
        id=row["id"],
        topic=row["topic"],
        private=bool(row["private"]),
        active=bool(row["active"]),
        started_at=from_storage(row["started_at"]),
        touched_at=from_storage(row["touched_at"]),
        notes=[
            f"Summary: {note['text']}" if note["kind"] == "summary" else note["text"]
            for note in notes
        ],
    )
