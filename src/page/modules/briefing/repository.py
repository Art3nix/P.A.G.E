"""The only code that reads or writes the briefing table."""

from datetime import date, time

from page.core.db import Database
from page.modules.briefing.models import Schedule


class SqliteSchedule:
    def __init__(self, database: Database) -> None:
        self._database = database

    def get(self) -> Schedule | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT at, last_day FROM briefing_schedule").fetchone()
        if row is None:
            return None
        return Schedule(
            at=time.fromisoformat(row["at"]), last_day=date.fromisoformat(row["last_day"])
        )

    def save(self, schedule: Schedule | None) -> None:
        with self._database.write() as connection:
            if schedule is None:
                connection.execute("DELETE FROM briefing_schedule")
                return
            connection.execute(
                "INSERT INTO briefing_schedule (id, at, last_day) VALUES (1, ?, ?)"
                " ON CONFLICT (id) DO UPDATE SET at = excluded.at, last_day = excluded.last_day",
                (f"{schedule.at:%H:%M}", schedule.last_day.isoformat()),
            )
