"""Messages that P.A.G.E sends by itself, such as reminders.

They are stored first and delivered later, so none is lost when no page is open. Every channel, such
as the web page, keeps its own place in the list. Adding a channel changes nothing for the others.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.core.ports import Clock

FIRST_LOOK = timedelta(days=1)
"""How far back a channel looks when it is used for the first time."""
LONGEST_NOTICE = 4000


@dataclass(frozen=True)
class Notice:
    id: int
    module: str
    text: str
    created_at: datetime
    urgent: bool = False
    """Whether it is worth calling the owner."""


class Outbox:
    def __init__(self, database: Database, clock: Clock) -> None:
        self._database = database
        self._clock = clock

    def add(self, module: str, text: str, key: str, *, urgent: bool = False) -> None:
        """Store a message. The same key from the same module is stored only once."""
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO core_notices (module, key, text, created_at, urgent)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (module, key) DO NOTHING",
                (module, key, text[:LONGEST_NOTICE], to_storage(self._clock.now()), int(urgent)),
            )

    def undelivered(self, channel: str, limit: int = 50) -> list[Notice]:
        """The messages that a channel has not delivered yet, oldest first."""
        with self._database.read() as connection:
            cursor = connection.execute(
                "SELECT notice_id FROM core_cursors WHERE channel = ?", (channel,)
            ).fetchone()
            since = "" if cursor else to_storage(self._clock.now() - FIRST_LOOK)
            rows = connection.execute(
                "SELECT * FROM core_notices WHERE id > ? AND created_at >= ? ORDER BY id LIMIT ?",
                (cursor["notice_id"] if cursor else 0, since, limit),
            )
            return [
                Notice(
                    row["id"],
                    row["module"],
                    row["text"],
                    from_storage(row["created_at"]),
                    bool(row["urgent"]),
                )
                for row in rows
            ]

    def mark_delivered(self, channel: str, notice_id: int) -> None:
        """Remember that a channel delivered everything up to and including this message."""
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO core_cursors (channel, notice_id) VALUES (?, ?)"
                " ON CONFLICT (channel) DO UPDATE"
                " SET notice_id = max(notice_id, excluded.notice_id)",
                (channel, notice_id),
            )

    def for_module(self, module: str) -> "ModuleNotifier":
        return ModuleNotifier(self, module)


class ModuleNotifier:
    """The `Notifier` that one module gets."""

    def __init__(self, outbox: Outbox, module: str) -> None:
        self._outbox = outbox
        self._module = module

    def send(self, text: str, key: str, *, urgent: bool = False) -> None:
        self._outbox.add(self._module, text, key, urgent=urgent)
