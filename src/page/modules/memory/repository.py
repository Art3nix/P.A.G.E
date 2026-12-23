"""The only code that reads or writes the memory tables."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.memory.models import Fact, SaveFact, Topic

_FACTS = (
    "SELECT fact.*, topic.name AS topic FROM memory_facts AS fact"
    " JOIN memory_topics AS topic ON topic.id = fact.topic_id"
)


class SqliteFacts:
    def __init__(self, database: Database) -> None:
        self._database = database

    def topics(self) -> list[Topic]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT topic.name, topic.description,"
                " sum(fact.private = 0) AS facts, sum(fact.private = 1) AS private_facts"
                " FROM memory_topics AS topic JOIN memory_facts AS fact"
                " ON fact.topic_id = topic.id AND fact.undone_at IS NULL"
                " GROUP BY topic.id ORDER BY topic.name"
            )
            return [Topic(**dict(row)) for row in rows]

    def save(self, request: SaveFact, description: str, now: datetime, *, private: bool) -> Fact:
        with self._database.write() as connection:
            earlier = connection.execute(
                f"{_FACTS} WHERE fact.request_key = ?", (request.request_key,)
            ).fetchone()
            if earlier is not None:
                return _fact(earlier)
            connection.execute(
                "INSERT INTO memory_topics (name, description, created_at) VALUES (?, ?, ?)"
                # The topic may be left over from facts that are all gone.
                " ON CONFLICT (name) DO UPDATE SET description = excluded.description",
                (request.topic, description, to_storage(now)),
            )
            fact_id = connection.execute(
                "INSERT INTO memory_facts (topic_id, text, private, created_at, request_key)"
                " VALUES ((SELECT id FROM memory_topics WHERE name = ?), ?, ?, ?, ?)",
                (request.topic, request.text, int(private), to_storage(now), request.request_key),
            ).lastrowid
            row = connection.execute(f"{_FACTS} WHERE fact.id = ?", (fact_id,)).fetchone()
            return _fact(row)

    def all(self) -> list[Fact]:
        with self._database.read() as connection:
            rows = connection.execute(f"{_FACTS} WHERE fact.undone_at IS NULL ORDER BY fact.id")
            return [_fact(row) for row in rows]

    def undo(self, fact_id: int, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE memory_facts SET undone_at = ? WHERE id = ? AND undone_at IS NULL",
                (to_storage(now), fact_id),
            )

    def delete(self, fact_id: int) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM memory_facts WHERE id = ?", (fact_id,))


def _fact(row: sqlite3.Row) -> Fact:
    return Fact(
        id=row["id"],
        topic=row["topic"],
        text=row["text"],
        private=bool(row["private"]),
        created_at=from_storage(row["created_at"]),
    )
