"""The only code that reads or writes the ideas tables."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.ideas.models import AddIdea, AddNote, Idea


class SqliteIdeas:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add(self, request: AddIdea, now: datetime) -> Idea:
        with self._database.write() as connection:
            row = connection.execute(
                "SELECT * FROM ideas_items WHERE request_key = ?", (request.request_key,)
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "INSERT INTO ideas_items"
                    " (text, topic, private, created_at, touched_at, request_key)"
                    " VALUES (?, ?, ?, ?, ?, ?) RETURNING *",
                    (
                        request.text,
                        request.topic,
                        int(request.private),
                        to_storage(now),
                        to_storage(now),
                        request.request_key,
                    ),
                ).fetchone()
            return _idea(connection, row)

    def get(self, idea_id: int) -> Idea | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM ideas_items WHERE id = ?", (idea_id,)
            ).fetchone()
            return None if row is None else _idea(connection, row)

    def all(self, *, set_aside: bool) -> list[Idea]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM ideas_items WHERE (set_aside_at IS NOT NULL) = ?"
                " ORDER BY created_at DESC, id DESC",
                (int(set_aside),),
            ).fetchall()
            return [_idea(connection, row) for row in rows]

    def add_note(self, request: AddNote, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO ideas_notes (idea_id, text, created_at, request_key)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (request_key) DO NOTHING",
                (request.idea_id, request.note, to_storage(now), request.request_key),
            )
            _touch(connection, request.idea_id, now)

    def rewrite(self, idea_id: int, text: str, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute("UPDATE ideas_items SET text = ? WHERE id = ?", (text, idea_id))
            _touch(connection, idea_id, now)

    def set_aside(self, idea_id: int, since: datetime | None, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE ideas_items SET set_aside_at = ? WHERE id = ?",
                (None if since is None else to_storage(since), idea_id),
            )
            _touch(connection, idea_id, now)

    def delete(self, idea_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM ideas_items WHERE id = ?", (idea_id,))


def _touch(connection: sqlite3.Connection, idea_id: int, now: datetime) -> None:
    connection.execute(
        "UPDATE ideas_items SET touched_at = ? WHERE id = ?", (to_storage(now), idea_id)
    )


def _idea(connection: sqlite3.Connection, row: sqlite3.Row) -> Idea:
    notes = connection.execute(
        "SELECT text FROM ideas_notes WHERE idea_id = ? ORDER BY id", (row["id"],)
    )
    return Idea(
        id=row["id"],
        text=row["text"],
        topic=row["topic"],
        private=bool(row["private"]),
        created_at=from_storage(row["created_at"]),
        touched_at=from_storage(row["touched_at"]),
        set_aside_at=None if row["set_aside_at"] is None else from_storage(row["set_aside_at"]),
        notes=[note["text"] for note in notes],
    )
