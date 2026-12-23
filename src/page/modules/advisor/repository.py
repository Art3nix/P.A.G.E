"""The only code that reads or writes the advisor tables."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.advisor.models import Kind, Memory, Remember


class SqliteMemory:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, request: Remember, now: datetime) -> Memory:
        with self._database.write() as connection:
            row = connection.execute(
                "SELECT * FROM advisor_memories WHERE request_key = ?", (request.request_key,)
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "INSERT INTO advisor_memories (kind, text, created_at, request_key)"
                    " VALUES (?, ?, ?, ?) RETURNING *",
                    (request.kind.value, request.text, to_storage(now), request.request_key),
                ).fetchone()
            return _memory(row)

    def get(self, memory_id: int) -> Memory | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM advisor_memories WHERE id = ?", (memory_id,)
            ).fetchone()
            return None if row is None else _memory(row)

    def all(self) -> list[Memory]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM advisor_memories ORDER BY id")
            return [_memory(row) for row in rows]

    def delete(self, memory_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM advisor_memories WHERE id = ?", (memory_id,))

    def talk_touched_at(self) -> datetime | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT touched_at FROM advisor_talk").fetchone()
            return None if row is None else from_storage(row["touched_at"])

    def touch_talk(self, now: datetime | None) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM advisor_talk")
            if now is not None:
                connection.execute(
                    "INSERT INTO advisor_talk (id, touched_at) VALUES (1, ?)", (to_storage(now),)
                )


def _memory(row: sqlite3.Row) -> Memory:
    return Memory(
        id=row["id"],
        kind=Kind(row["kind"]),
        text=row["text"],
        created_at=from_storage(row["created_at"]),
    )
