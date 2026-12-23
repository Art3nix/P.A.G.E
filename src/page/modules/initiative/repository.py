"""The only code that reads or writes the initiative tables."""

from collections.abc import Iterable
from datetime import datetime, time

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.core.registry import Signal
from page.modules.initiative.models import Quiet


class SqliteTold:
    def __init__(self, database: Database) -> None:
        self._database = database

    def known(self, keys: Iterable[str]) -> set[str]:
        with self._database.read() as connection:
            told = {row["key"] for row in connection.execute("SELECT key FROM initiative_told")}
            return told.intersection(keys)

    def messages_since(self, moment: datetime) -> int:
        with self._database.read() as connection:
            # What was said at one moment was one message.
            [count] = connection.execute(
                "SELECT count(DISTINCT told_at) FROM initiative_told"
                " WHERE told_at >= ? AND urgent = 0",
                (to_storage(moment),),
            ).fetchone()
            return count

    def remember(self, signals: Iterable[Signal], now: datetime, forget_before: datetime) -> None:
        with self._database.write() as connection:
            connection.executemany(
                "INSERT INTO initiative_told (key, told_at, urgent) VALUES (?, ?, ?)"
                " ON CONFLICT (key) DO NOTHING",
                [(signal.key, to_storage(now), int(signal.urgent)) for signal in signals],
            )
            connection.execute(
                "DELETE FROM initiative_told WHERE told_at < ?", (to_storage(forget_before),)
            )

    def quiet(self) -> Quiet:
        with self._database.read() as connection:
            row = connection.execute("SELECT * FROM initiative_quiet").fetchone()
        return Quiet(
            from_time=time.fromisoformat(row["from_time"]),
            to_time=time.fromisoformat(row["to_time"]),
            until=None if row["until"] is None else from_storage(row["until"]),
        )

    def set_quiet(self, quiet: Quiet) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE initiative_quiet SET from_time = ?, to_time = ?, until = ?",
                (
                    f"{quiet.from_time:%H:%M}",
                    f"{quiet.to_time:%H:%M}",
                    None if quiet.until is None else to_storage(quiet.until),
                ),
            )
