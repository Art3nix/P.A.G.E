"""The only code that reads or writes the world tables."""

import sqlite3
from collections.abc import Sequence

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.core.ports import FoundPlace, Headline, WeatherHour
from page.modules.world.models import Feed


class SqliteWorld:
    def __init__(self, database: Database) -> None:
        self._database = database

    def place(self) -> FoundPlace | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT name, latitude, longitude FROM world_place").fetchone()
            return None if row is None else FoundPlace(**dict(row))

    def set_place(self, place: FoundPlace, hours: Sequence[WeatherHour]) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO world_place (id, name, latitude, longitude)"
                " VALUES (1, ?, ?, ?)",
                (place.name, place.latitude, place.longitude),
            )
            _replace_hours(connection, hours)

    def hours(self) -> list[WeatherHour]:
        with self._database.read() as connection:
            return [
                WeatherHour(
                    from_storage(row["at"]),
                    row["temperature"],
                    row["rain"],
                    row["gusts"],
                    row["code"],
                )
                for row in connection.execute("SELECT * FROM world_hours ORDER BY at")
            ]

    def replace_hours(self, hours: Sequence[WeatherHour]) -> None:
        with self._database.write() as connection:
            _replace_hours(connection, hours)

    def feeds(self) -> list[Feed]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT id, url, name, problem FROM world_feeds ORDER BY id")
            return [Feed(**dict(row)) for row in rows]

    def add_feed(self, url: str, name: str) -> Feed:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO world_feeds (url, name) VALUES (?, ?) ON CONFLICT (url) DO NOTHING",
                (url, name),
            )
            row = connection.execute(
                "SELECT id, url, name, problem FROM world_feeds WHERE url = ?", (url,)
            ).fetchone()
            return Feed(**dict(row))

    def remove_feed(self, name: str) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM world_feeds WHERE name = ? COLLATE NOCASE", (name,))

    def replace_headlines(self, feed_id: int, headlines: Sequence[Headline]) -> None:
        with self._database.write() as connection:
            changed = connection.execute(
                "UPDATE world_feeds SET problem = '' WHERE id = ?", (feed_id,)
            ).rowcount
            connection.execute("DELETE FROM world_headlines WHERE feed_id = ?", (feed_id,))
            if not changed:
                return  # The owner removed the feed while it was being read.
            connection.executemany(
                "INSERT INTO world_headlines (feed_id, title, link, published_at)"
                " VALUES (?, ?, ?, ?)",
                [
                    (
                        feed_id,
                        item.title,
                        item.link,
                        to_storage(item.published_at) if item.published_at else None,
                    )
                    for item in headlines
                ],
            )

    def set_problem(self, feed_id: int, problem: str) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE world_feeds SET problem = ? WHERE id = ?", (problem, feed_id)
            )

    def headlines(self) -> list[tuple[str, Headline]]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT feed.name, item.title, item.link, item.published_at"
                " FROM world_headlines AS item JOIN world_feeds AS feed ON feed.id = item.feed_id"
                " ORDER BY feed.id, item.id"
            )
            return [
                (
                    row["name"],
                    Headline(
                        row["title"],
                        row["link"],
                        from_storage(row["published_at"]) if row["published_at"] else None,
                    ),
                )
                for row in rows
            ]


def _replace_hours(connection: sqlite3.Connection, hours: Sequence[WeatherHour]) -> None:
    connection.execute("DELETE FROM world_hours")
    connection.executemany(
        "INSERT INTO world_hours (at, temperature, rain, gusts, code) VALUES (?, ?, ?, ?, ?)",
        [
            (to_storage(hour.at), hour.temperature, hour.rain, hour.gusts, hour.code)
            for hour in hours
        ],
    )
