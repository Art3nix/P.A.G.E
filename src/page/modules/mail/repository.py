"""The only code that reads or writes the mail tables."""

import sqlite3
from collections.abc import Sequence

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.core.ports import MailInBox, RemoteMail
from page.modules.mail.models import StoredMail, SyncStatus


class SqliteMails:
    def __init__(self, database: Database) -> None:
        self._database = database

    def replace_all(self, inbox: Sequence[MailInBox], status: SyncStatus) -> None:
        with self._database.write() as connection:
            here = {item.id for item in inbox}
            for row in connection.execute("SELECT remote_id FROM mail_messages").fetchall():
                if row["remote_id"] not in here:
                    connection.execute(
                        "DELETE FROM mail_messages WHERE remote_id = ?", (row["remote_id"],)
                    )
            for item in inbox:
                if item.mail is None:
                    connection.execute(
                        "UPDATE mail_messages SET unread = ? WHERE remote_id = ?",
                        (int(item.unread), item.id),
                    )
                else:
                    _add(connection, item.mail, item.unread)
            _save_status(connection, status)

    def save_status(self, status: SyncStatus) -> None:
        with self._database.write() as connection:
            _save_status(connection, status)

    def clear(self) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM mail_messages")
            connection.execute("DELETE FROM mail_status")

    def status(self) -> SyncStatus:
        with self._database.read() as connection:
            row = connection.execute("SELECT * FROM mail_status").fetchone()
        if row is None:
            return SyncStatus()
        return SyncStatus(
            synced_at=row["synced_at"] and from_storage(row["synced_at"]),
            tried_at=row["tried_at"] and from_storage(row["tried_at"]),
            problem_code=row["problem_code"],
            problem=row["problem"],
        )

    def all(self) -> list[StoredMail]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM mail_messages ORDER BY received_at DESC, number DESC"
            )
            return [_stored(row) for row in rows]

    def get(self, number: int) -> StoredMail | None:
        with self._database.read() as connection:
            row = connection.execute(
                "SELECT * FROM mail_messages WHERE number = ?", (number,)
            ).fetchone()
        return None if row is None else _stored(row)

    def watches(self) -> list[str]:
        with self._database.read() as connection:
            rows = connection.execute("SELECT words FROM mail_watches ORDER BY words")
            return [row["words"] for row in rows]

    def watch(self, words: str) -> None:
        with self._database.write() as connection:
            connection.execute("INSERT OR IGNORE INTO mail_watches (words) VALUES (?)", (words,))

    def unwatch(self, words: str) -> None:
        with self._database.write() as connection:
            connection.execute("DELETE FROM mail_watches WHERE words = ?", (words,))


def _add(connection: sqlite3.Connection, mail: RemoteMail, unread: bool) -> None:
    connection.execute(
        "INSERT INTO mail_messages (remote_id, sender, address, answer_to, subject, message_id,"
        " received_at, newsletter, beginning, unread) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT (remote_id) DO UPDATE SET unread = excluded.unread",
        (
            mail.id,
            mail.sender,
            mail.address,
            mail.answer_to,
            mail.subject,
            mail.message_id,
            to_storage(mail.received_at),
            int(mail.newsletter),
            mail.beginning,
            int(unread),
        ),
    )


def _save_status(connection: sqlite3.Connection, status: SyncStatus) -> None:
    connection.execute(
        "INSERT OR REPLACE INTO mail_status (id, synced_at, tried_at, problem_code, problem)"
        " VALUES (1, ?, ?, ?, ?)",
        (
            status.synced_at and to_storage(status.synced_at),
            status.tried_at and to_storage(status.tried_at),
            status.problem_code,
            status.problem,
        ),
    )


def _stored(row: sqlite3.Row) -> StoredMail:
    mail = RemoteMail(
        id=row["remote_id"],
        sender=row["sender"],
        address=row["address"],
        answer_to=row["answer_to"],
        subject=row["subject"],
        message_id=row["message_id"],
        received_at=from_storage(row["received_at"]),
        newsletter=bool(row["newsletter"]),
        beginning=row["beginning"],
    )
    return StoredMail(row["number"], mail, bool(row["unread"]))
