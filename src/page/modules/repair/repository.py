"""The only code that reads or writes the repair tables."""

import sqlite3
from collections.abc import Sequence
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.core.failures import Failure
from page.modules.repair.models import Draft, Issue, Kind, Status

_NOTE = """
    INSERT INTO repair_issues (kind, key, title, action, code, file, function, line, private,
        own_words, count, first_at, last_at, request_key, status)
    VALUES (:kind, :key, :title, :action, :code, :file, :function, :line, :private,
        :own_words, 1, :now, :now, :request_key, 'open')
    ON CONFLICT (key) DO UPDATE SET
        count = count + 1, last_at = excluded.last_at, line = excluded.line,
        request_key = excluded.request_key,
        own_words = min(own_words, excluded.own_words),
        status = CASE status WHEN 'fixed' THEN 'open' ELSE status END,
        unasked_at = CASE status WHEN 'fixed' THEN NULL ELSE unasked_at END
    RETURNING *
"""
"""Something that comes back after it was fixed is open again. What is ignored stays ignored."""


class SqliteIssues:
    def __init__(self, database: Database) -> None:
        self._database = database

    def add_failures(self, failures: Sequence[Failure], now: datetime) -> None:
        with self._database.write() as connection:
            for item in failures:
                # The line is not part of the key, because it moves with every change of the file.
                key = " ".join(("failure", item.action, item.code, item.file, item.function))
                title = f"{item.action} failed with {item.code}"
                _note(connection, Kind.FAILURE, key, title, now, failure=item)

    def add_wish(
        self,
        wish: str,
        now: datetime,
        *,
        private: bool,
        request_key: str | None = None,
        own_words: bool = False,
    ) -> Issue:
        # A private wish and the same one in the open stay apart.
        words = " ".join(wish.casefold().split()).strip(".!")
        key = f"private wish {words}" if private else f"wish {words}"
        with self._database.write() as connection:
            if request_key is not None:
                row = connection.execute(
                    "SELECT * FROM repair_issues WHERE request_key = ?", (request_key,)
                ).fetchone()
                if row is not None:
                    return _issue(row)
            return _note(
                connection,
                Kind.WISH,
                key,
                wish,
                now,
                private=private,
                own_words=own_words,
                request_key=request_key,
            )

    def reword(self, issue_id: int, wish: str) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE repair_issues SET title = ?, private = 0, own_words = 0, key = ?"
                " WHERE id = ?",
                (wish, f"reworded {issue_id}", issue_id),
            )

    def get(self, issue_id: int) -> Issue | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM repair_issues WHERE id = ?", (issue_id,)
            ).fetchone()
            return None if row is None else _issue(row)

    def all(self) -> list[Issue]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT * FROM repair_issues ORDER BY last_at DESC, id DESC")
            return [_issue(row) for row in rows]

    def draft(self, issue_id: int) -> Draft | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM repair_drafts WHERE issue_id = ? ORDER BY id DESC LIMIT 1",
                (issue_id,),
            ).fetchone()
        if row is None:
            return None
        return Draft(
            id=row["id"],
            issue_id=row["issue_id"],
            summary=row["summary"],
            patch=row["patch"],
            created_at=from_storage(row["created_at"]),
        )

    def set_status(self, issue_id: int, status: Status) -> None:
        """Also takes the issue away from an agent that is working on it."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE repair_issues SET status = ?, worker = NULL, step = '', problem = ''"
                " WHERE id = ?",
                (status, issue_id),
            )

    def want_draft(self, issue_id: int, now: datetime, *, unasked: bool = False) -> None:
        """Put an issue in the queue. One that is already in it stays where it is."""
        with self._database.write() as connection:
            connection.execute(
                "UPDATE repair_issues SET status = 'waiting', wanted_at = ?, not_before = NULL,"
                " attempts = 0, step = '', problem = '',"
                " unasked_at = CASE WHEN ? THEN ? ELSE unasked_at END"
                " WHERE id = ? AND private = 0 AND status NOT IN ('waiting', 'working')",
                (to_storage(now), int(unasked), to_storage(now), issue_id),
            )

    def last_unasked(self) -> datetime | None:
        with self._database.read() as connection:
            row = connection.execute("SELECT max(unasked_at) AS at FROM repair_issues").fetchone()
            return from_storage(row["at"]) if row["at"] else None

    def never_tried(self) -> list[Issue]:
        """Open issues that P.A.G.E has not started on by itself yet."""
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM repair_issues"
                " WHERE status = 'open' AND private = 0 AND own_words = 0 AND unasked_at IS NULL"
                " ORDER BY kind = 'wish', count DESC, id"
            )
            return [_issue(row) for row in rows]

    def claim(self, worker: str, now: datetime, until: datetime, most: int) -> Issue | None:
        with self._database.write() as connection:
            moment = to_storage(now)
            # Work that P.A.G.E was stopped in the middle of. The third time is not a coincidence.
            connection.execute(
                "UPDATE repair_issues SET worker = NULL, step = '',"
                " status = CASE WHEN attempts >= ? THEN 'failed' ELSE 'waiting' END,"
                " problem = CASE WHEN attempts >= ? THEN 'It was interrupted too often.' ELSE ''"
                " END WHERE status = 'working' AND worker_until <= ?",
                (most, most, moment),
            )
            row = connection.execute(
                "UPDATE repair_issues SET status = 'working', worker = ?, worker_until = ?,"
                " attempts = attempts + 1, step = 'Starting' WHERE id = ("
                " SELECT id FROM repair_issues WHERE status = 'waiting' AND private = 0"
                " AND (not_before IS NULL OR not_before <= ?)"
                " AND NOT EXISTS (SELECT 1 FROM repair_issues WHERE status = 'working')"
                " ORDER BY unasked_at IS NOT NULL, wanted_at, id LIMIT 1) RETURNING *",
                (worker, to_storage(until), moment),
            ).fetchone()
            return None if row is None else _issue(row)

    def sign_in(self, issue_id: int, worker: str, step: str, until: datetime) -> bool:
        return self._update(
            "step = ?, worker_until = ?", (step, to_storage(until)), issue_id, worker
        )

    def finish(
        self, issue_id: int, worker: str, summary: str, patch: str, now: datetime
    ) -> int | None:
        with self._database.write() as connection:
            changed = connection.execute(
                "UPDATE repair_issues SET status = 'drafted', worker = NULL, step = ''"
                " WHERE id = ? AND worker = ?",
                (issue_id, worker),
            )
            if changed.rowcount == 0:
                return None
            row = connection.execute(
                "INSERT INTO repair_drafts (issue_id, summary, patch, created_at)"
                " VALUES (?, ?, ?, ?) RETURNING id",
                (issue_id, summary, patch, to_storage(now)),
            ).fetchone()
            return row["id"]

    def fail(self, issue_id: int, worker: str, problem: str) -> bool:
        return self._update(
            "status = 'failed', worker = NULL, step = '', problem = ?", (problem,), issue_id, worker
        )

    def put_back(self, issue_id: int, worker: str, reason: str, until: datetime) -> None:
        self._update(
            "status = 'waiting', worker = NULL, attempts = attempts - 1, step = ?, not_before = ?",
            (reason, to_storage(until)),
            issue_id,
            worker,
        )

    def _update(self, change: str, values: tuple[str, ...], issue_id: int, worker: str) -> bool:
        """Change an issue only while this worker still has it."""
        with self._database.write() as connection:
            result = connection.execute(
                f"UPDATE repair_issues SET {change} WHERE id = ? AND worker = ?",  # noqa: S608
                (*values, issue_id, worker),
            )
            return result.rowcount > 0


def _note(
    connection: sqlite3.Connection,
    kind: Kind,
    key: str,
    title: str,
    now: datetime,
    *,
    failure: Failure | None = None,
    private: bool = False,
    own_words: bool = False,
    request_key: str | None = None,
) -> Issue:
    """Add an issue, or count it once more."""
    values = {
        "kind": kind,
        "key": key,
        "title": title,
        "action": failure.action if failure else "",
        "code": failure.code if failure else "",
        "file": failure.file if failure else "",
        "function": failure.function if failure else "",
        "line": failure.line if failure else 0,
        "private": int(private),
        "own_words": int(own_words),
        "now": to_storage(now),
        "request_key": request_key,
    }
    return _issue(connection.execute(_NOTE, values).fetchone())


def _issue(row: sqlite3.Row) -> Issue:
    return Issue(
        id=row["id"],
        kind=Kind(row["kind"]),
        title=row["title"],
        status=Status(row["status"]),
        count=row["count"],
        first_at=from_storage(row["first_at"]),
        last_at=from_storage(row["last_at"]),
        private=bool(row["private"]),
        own_words=bool(row["own_words"]),
        action=row["action"],
        code=row["code"],
        file=row["file"],
        function=row["function"],
        line=row["line"],
        step=row["step"],
        problem=row["problem"],
    )
