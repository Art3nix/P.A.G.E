"""The only code that reads or writes the memory tables."""

import sqlite3
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.memory.models import EarlierFact, Fact, Origin, SaveFact, Topic

_FACTS = (
    "SELECT fact.*, topic.name AS topic FROM memory_facts AS fact"
    " JOIN memory_topics AS topic ON topic.id = fact.topic_id"
)

_IN_USE = "fact.undone_at IS NULL AND fact.replaced_by IS NULL"


class SqliteFacts:
    def __init__(self, database: Database) -> None:
        self._database = database

    def topics(self) -> list[Topic]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT topic.name, topic.description,"  # noqa: S608 - only fixed text
                " sum(fact.private = 0) AS facts, sum(fact.private = 1) AS private_facts"
                " FROM memory_topics AS topic JOIN memory_facts AS fact"
                f" ON fact.topic_id = topic.id AND {_IN_USE}"
                " GROUP BY topic.id ORDER BY topic.name"
            )
            return [Topic(**dict(row)) for row in rows]

    def save(
        self, request: SaveFact, description: str, now: datetime, *, private: bool
    ) -> Fact | None:
        with self._database.write() as connection:
            earlier = connection.execute(
                f"{_FACTS} WHERE fact.request_key = ?", (request.request_key,)
            ).fetchone()
            if earlier is not None:
                return _fact(earlier)
            if (
                request.replaces
                and not connection.execute(
                    f"SELECT 1 FROM memory_facts AS fact WHERE fact.id = ? AND {_IN_USE}",  # noqa: S608 - only fixed text
                    (request.replaces,),
                ).fetchone()
            ):
                return None
            connection.execute(
                "INSERT INTO memory_topics (name, description, created_at) VALUES (?, ?, ?)"
                # The topic may be left over from facts that are all gone.
                " ON CONFLICT (name) DO UPDATE SET description = excluded.description",
                (request.topic, description, to_storage(now)),
            )
            fact_id = connection.execute(
                "INSERT INTO memory_facts (topic_id, text, private, created_at, request_key, said)"
                " VALUES ((SELECT id FROM memory_topics WHERE name = ?), ?, ?, ?, ?, ?)",
                (
                    request.topic,
                    request.text,
                    int(private),
                    to_storage(now),
                    request.request_key,
                    request.said,
                ),
            ).lastrowid
            if request.replaces:
                connection.execute(
                    "UPDATE memory_facts SET replaced_by = ? WHERE id = ?",
                    (fact_id, request.replaces),
                )
            row = connection.execute(f"{_FACTS} WHERE fact.id = ?", (fact_id,)).fetchone()
            return _fact(row)

    def all(self) -> list[Fact]:
        with self._database.read() as connection:
            rows = connection.execute(f"{_FACTS} WHERE {_IN_USE} ORDER BY fact.id")
            return [_fact(row) for row in rows]

    def origin(self, fact: Fact) -> Origin:
        with self._database.read() as connection:
            said = connection.execute(
                "SELECT said FROM memory_facts WHERE id = ?", (fact.id,)
            ).fetchone()
            rows = connection.execute(
                "WITH RECURSIVE earlier (id, text, created_at) AS ("
                " SELECT id, text, created_at FROM memory_facts WHERE replaced_by = ?"
                " UNION ALL SELECT older.id, older.text, older.created_at"
                " FROM memory_facts AS older JOIN earlier ON older.replaced_by = earlier.id)"
                " SELECT text, created_at FROM earlier ORDER BY id DESC",
                (fact.id,),
            )
            return Origin(
                fact=fact,
                said=said["said"] if said else None,
                earlier=[
                    EarlierFact(text=row["text"], created_at=from_storage(row["created_at"]))
                    for row in rows
                ],
            )

    def undo(self, fact_id: int, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE memory_facts SET undone_at = ? WHERE id = ? AND undone_at IS NULL",
                (to_storage(now), fact_id),
            )
            # What it replaced is true again.
            connection.execute(
                "UPDATE memory_facts SET replaced_by = NULL WHERE replaced_by = ?", (fact_id,)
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
