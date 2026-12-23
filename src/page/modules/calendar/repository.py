"""The only code that reads or writes the calendar tables."""

import sqlite3
from collections.abc import Sequence
from datetime import date, datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.modules.calendar.models import Event, Source, SyncStatus


class SqliteEvents:
    def __init__(self, database: Database) -> None:
        self._database = database

    def replace_all(
        self, events: Sequence[Event], sources: Sequence[Source], status: SyncStatus
    ) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM calendar_events")
            _add_events(connection, events)
            connection.execute("DELETE FROM calendar_sources")
            connection.executemany(
                "INSERT OR REPLACE INTO calendar_sources (address, name, writable)"
                " VALUES (?, ?, ?)",
                [(source.address, source.name, int(source.writable)) for source in sources],
            )
            _save_status(connection, status)

    def replace_one(self, address: str, events: Sequence[Event]) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM calendar_events WHERE address = ?", (address,))
            _add_events(connection, events)

    def save_status(self, status: SyncStatus) -> None:
        with self._database.write() as connection:
            _save_status(connection, status)

    def clear(self) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM calendar_events")
            connection.execute("DELETE FROM calendar_sources")
            connection.execute("DELETE FROM calendar_status")

    def sources(self) -> list[Source]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT calendar_sources.* FROM calendar_sources"
                " LEFT JOIN calendar_events ON calendar_events.calendar = calendar_sources.name"
                " GROUP BY calendar_sources.address"
                " ORDER BY COUNT(calendar_events.id) DESC, calendar_sources.name"
            )
            return [
                Source(address=row["address"], name=row["name"], writable=bool(row["writable"]))
                for row in rows
            ]

    def status(self) -> SyncStatus:
        with self._database.read() as connection:
            row = connection.execute("SELECT * FROM calendar_status").fetchone()
        if row is None:
            return SyncStatus()
        return SyncStatus(
            synced_at=_load_time(row["synced_at"]),
            first_day=_load_day(row["first_day"]),
            last_day=_load_day(row["last_day"]),
            gaps=row["gaps"],
            tried_at=_load_time(row["tried_at"]),
            problem_code=row["problem_code"],
            problem=row["problem"],
        )

    def timed_between(self, start: datetime, end: datetime) -> list[Event]:
        with self._database.read() as connection:
            rows = connection.execute(
                # The second half finds events that have no length.
                "SELECT * FROM calendar_events"
                " WHERE starts_at < ? AND (ends_at > ? OR starts_at >= ?)"
                " ORDER BY starts_at, ends_at, title",
                (to_storage(end), to_storage(start), to_storage(start)),
            )
            return [_event(row) for row in rows]

    def all_day_between(self, first: date, last: date) -> list[Event]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM calendar_events WHERE first_day <= ? AND last_day >= ?"
                " ORDER BY first_day, title",
                (last.isoformat(), first.isoformat()),
            )
            return [_event(row) for row in rows]


def _add_events(connection: sqlite3.Connection, events: Sequence[Event]) -> None:
    connection.executemany(
        "INSERT INTO calendar_events"
        " (calendar, title, place, busy, starts_at, ends_at, first_day, last_day, address,"
        " occurrence, guests)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                event.calendar,
                event.title,
                event.place,
                int(event.busy),
                _store_time(event.starts_at),
                _store_time(event.ends_at),
                _store_day(event.first_day),
                _store_day(event.last_day),
                event.address,
                event.occurrence,
                int(event.guests),
            )
            for event in events
        ],
    )


def _save_status(connection: sqlite3.Connection, status: SyncStatus) -> None:
    connection.execute(
        "INSERT OR REPLACE INTO calendar_status"
        " (id, synced_at, first_day, last_day, gaps, tried_at, problem_code, problem)"
        " VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
        (
            _store_time(status.synced_at),
            _store_day(status.first_day),
            _store_day(status.last_day),
            status.gaps,
            _store_time(status.tried_at),
            status.problem_code,
            status.problem,
        ),
    )


def _event(row: sqlite3.Row) -> Event:
    return Event(
        calendar=row["calendar"],
        title=row["title"],
        place=row["place"],
        busy=bool(row["busy"]),
        starts_at=_load_time(row["starts_at"]),
        ends_at=_load_time(row["ends_at"]),
        first_day=_load_day(row["first_day"]),
        last_day=_load_day(row["last_day"]),
        address=row["address"],
        occurrence=row["occurrence"],
        guests=bool(row["guests"]),
    )


def _store_time(moment: datetime | None) -> str | None:
    return None if moment is None else to_storage(moment)


def _load_time(text: str | None) -> datetime | None:
    return None if text is None else from_storage(text)


def _store_day(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def _load_day(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)
