"""Keeps the conversation of one channel in the database, so that it goes on after a restart.

`Chat` never hands over a private exchange, so none can be in here.
"""

import sqlite3
from collections.abc import Sequence

from pydantic import TypeAdapter, ValidationError

from page.core.chat import Line
from page.core.clock import to_storage
from page.core.db import Database
from page.core.errors import PageError
from page.core.logging import log_failure
from page.core.ports import Clock
from page.core.provider import Message

KEPT_EXCHANGES = 40
"""Questions with their answers. Older ones are deleted."""
_LINES = TypeAdapter(list[Line])
_MESSAGES = TypeAdapter(list[Message])


class StoredTranscript:
    def __init__(self, database: Database, clock: Clock, channel: str) -> None:
        self._database = database
        self._clock = clock
        self._channel = channel

    def load(self) -> tuple[list[Line], list[Message]]:
        lines: list[Line] = []
        messages: list[Message] = []
        try:
            with self._database.read() as connection:
                rows = connection.execute(
                    "SELECT lines, messages FROM core_chat WHERE channel = ? ORDER BY id",
                    (self._channel,),
                ).fetchall()
            for row in rows:
                lines += _LINES.validate_json(row["lines"])
                messages += _MESSAGES.validate_json(row["messages"])
        except (PageError, sqlite3.Error, ValidationError) as error:
            # Starting with an empty conversation is better than not starting.
            log_failure("chat.load", type(error).__name__)
            return [], []
        return lines, messages

    def add(self, lines: Sequence[Line], messages: Sequence[Message]) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO core_chat (channel, lines, messages, created_at) VALUES (?, ?, ?, ?)",
                (
                    self._channel,
                    _LINES.dump_json(list(lines)).decode(),
                    _MESSAGES.dump_json(list(messages)).decode(),
                    to_storage(self._clock.now()),
                ),
            )
            connection.execute(
                "DELETE FROM core_chat WHERE channel = ? AND id NOT IN"
                " (SELECT id FROM core_chat WHERE channel = ? ORDER BY id DESC LIMIT ?)",
                (self._channel, self._channel, KEPT_EXCHANGES),
            )

    def clear(self) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM core_chat WHERE channel = ?", (self._channel,))
