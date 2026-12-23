"""The only code that reads or writes the laptop tables."""

from datetime import datetime

from pydantic import ValidationError

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.core.ports import LaptopReport, Order, OrderKind, OrderResult
from page.modules.laptop.models import LastReport, OrderState


class SqliteOrders:
    def __init__(self, database: Database) -> None:
        self._database = database

    def save_report(self, report: LaptopReport, now: datetime) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO laptop_report (id, report, seen_at) VALUES (1, ?, ?)"
                " ON CONFLICT (id) DO UPDATE SET report = excluded.report,"
                " seen_at = excluded.seen_at",
                (report.model_dump_json(), to_storage(now)),
            )

    def last_report(self) -> LastReport | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT report, seen_at FROM laptop_report").fetchone()
        if row is None:
            return None
        try:
            report = LaptopReport.model_validate_json(row["report"])
        except ValidationError:  # From another version. The laptop will send a new one.
            return None
        return LastReport(report, from_storage(row["seen_at"]))

    def add(self, kind: OrderKind, text: str, now: datetime) -> int:
        with self._database.write() as connection:
            number = connection.execute(
                "INSERT INTO laptop_orders (kind, text, created_at) VALUES (?, ?, ?)",
                (kind.value, text, to_storage(now)),
            ).lastrowid
        return number or 0

    def take(self, now: datetime, not_before: datetime, forgotten: datetime) -> Order | None:
        """Mark the oldest order as taken.

        Deletes those that waited since before `not_before`, and all from before `forgotten`.
        """
        with self._database.read() as connection:
            waiting = connection.execute(
                "SELECT 1 FROM laptop_orders WHERE taken_at IS NULL LIMIT 1"
            ).fetchone()
        if waiting is None:
            return None  # Asked twice a second, so avoid the write.
        with self._database.write() as connection:
            connection.execute(
                "DELETE FROM laptop_orders"
                " WHERE (taken_at IS NULL AND created_at < ?) OR created_at < ?",
                (to_storage(not_before), to_storage(forgotten)),
            )
            row = connection.execute(
                "UPDATE laptop_orders SET taken_at = ? WHERE id ="
                " (SELECT min(id) FROM laptop_orders WHERE taken_at IS NULL) RETURNING *",
                (to_storage(now),),
            ).fetchone()
        if row is None:
            return None
        return Order(id=row["id"], kind=OrderKind(row["kind"]), text=row["text"])

    def finish(self, result: OrderResult) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE laptop_orders SET worked = ?, result = ?"
                " WHERE id = ? AND taken_at IS NOT NULL AND result IS NULL",
                (int(result.worked), result.text, result.id),
            )

    def state(self, number: int) -> OrderState | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM laptop_orders WHERE id = ?", (number,)
            ).fetchone()
        if row is None:
            return None
        worked = None if row["worked"] is None else bool(row["worked"])
        return OrderState(row["taken_at"] is not None, worked, row["result"] or "")

    def withdraw(self, number: int) -> bool:
        """Delete an order. False if the laptop has already taken it, or it is gone."""
        with self._database.write() as connection:
            row = connection.execute(
                "DELETE FROM laptop_orders WHERE id = ? RETURNING taken_at", (number,)
            ).fetchone()
        return row is not None and row["taken_at"] is None
