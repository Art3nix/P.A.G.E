"""The only code that reads or writes the protocols tables."""

import sqlite3
from datetime import datetime

from page.core.clock import to_storage
from page.core.db import Database
from page.modules.protocols.models import Protocol


class SqliteProtocols:
    def __init__(self, database: Database) -> None:
        self._database = database

    def all(self) -> list[Protocol]:
        with self._database.read() as connection:
            steps: dict[int, list[str]] = {}
            for row in connection.execute(
                "SELECT protocol_id, sentence FROM protocols_steps ORDER BY protocol_id, position"
            ):
                steps.setdefault(row["protocol_id"], []).append(row["sentence"])
            return [
                Protocol(
                    name=row["name"], description=row["description"], steps=steps.get(row["id"], [])
                )
                for row in connection.execute("SELECT * FROM protocols_items ORDER BY id")
            ]

    def add(self, protocol: Protocol, now: datetime) -> bool:
        with self._database.write() as connection:
            cursor = connection.execute(
                "INSERT INTO protocols_items (name, description, created_at) VALUES (?, ?, ?)"
                " ON CONFLICT (name) DO NOTHING",
                (protocol.name, protocol.description, to_storage(now)),
            )
            if cursor.rowcount != 1:
                return False
            _write_steps(connection, protocol)
            return True

    def replace(self, protocol: Protocol) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE protocols_items SET description = ? WHERE name = ?",
                (protocol.description, protocol.name),
            )
            connection.execute(
                "DELETE FROM protocols_steps"
                " WHERE protocol_id = (SELECT id FROM protocols_items WHERE name = ?)",
                (protocol.name,),
            )
            _write_steps(connection, protocol)

    def delete(self, name: str) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM protocols_items WHERE name = ?", (name,))


def _write_steps(connection: sqlite3.Connection, protocol: Protocol) -> None:
    connection.executemany(
        "INSERT INTO protocols_steps (protocol_id, position, sentence)"
        " VALUES ((SELECT id FROM protocols_items WHERE name = ?), ?, ?)",
        [(protocol.name, place, step) for place, step in enumerate(protocol.steps, 1)],
    )
