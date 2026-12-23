"""The only code that reads or writes the files tables."""

import sqlite3
from collections.abc import Sequence
from datetime import datetime

from page.core.clock import from_storage, to_storage
from page.core.db import Database
from page.core.errors import PageError
from page.core.ports import FoundFile
from page.modules.files.models import AddFolder, Document, Folder, Passage
from page.modules.files.service import Hit

_ROOM = 100_000
"""How many passages a document has room for. The migration explains it."""


class SqliteFiles:
    def __init__(self, database: Database) -> None:
        self._database = database

    def folders(self) -> list[Folder]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT folder.*, count(file.id) AS files, count(file.problem) AS unread"
                " FROM files_folders AS folder"
                " LEFT JOIN files_documents AS file ON file.folder_id = folder.id"
                " GROUP BY folder.id ORDER BY folder.name"
            )
            return [_folder(row) for row in rows]

    def add(self, request: AddFolder) -> None:
        try:
            with self._database.write() as connection:
                connection.execute(
                    "INSERT INTO files_folders (name, path, shared) VALUES (?, ?, ?)",
                    (request.name, request.path, int(request.shared)),
                )
        except sqlite3.IntegrityError:
            raise PageError(
                "folder_known", f"There is a folder {request.name} already, or one at that path."
            ) from None

    def share(self, folder_id: int, *, shared: bool) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE files_folders SET shared = ? WHERE id = ?", (int(shared), folder_id)
            )

    def remove(self, folder_id: int) -> None:
        with self._database.write() as connection:
            _forget(connection, _ids(connection, folder_id))
            connection.execute("DELETE FROM files_folders WHERE id = ?", (folder_id,))

    def note_look(self, folder_id: int, now: datetime | None, problem: str | None) -> None:
        with self._database.write() as connection:
            connection.execute(
                "UPDATE files_folders SET read_at = coalesce(?, read_at), problem = ? WHERE id = ?",
                (None if now is None else to_storage(now), problem, folder_id),
            )

    def documents(self, folder_id: int) -> list[Document]:
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT id, name, size, changed_at, problem FROM files_documents"
                " WHERE folder_id = ? ORDER BY name",
                (folder_id,),
            )
            return [_document(row) for row in rows]

    def save(
        self, folder_id: int, file: FoundFile, passages: Sequence[Passage], problem: str | None
    ) -> None:
        with self._database.write() as connection:
            known = connection.execute("SELECT 1 FROM files_folders WHERE id = ?", (folder_id,))
            if known.fetchone() is None:
                return  # The owner removed the folder while it was being read.
            values = (file.size, to_storage(file.changed_at), problem)
            row = connection.execute(
                "INSERT INTO files_documents (folder_id, name, size, changed_at, problem)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT (folder_id, name) DO UPDATE SET"
                " size = excluded.size, changed_at = excluded.changed_at,"
                " problem = excluded.problem RETURNING id",
                (folder_id, file.name, *values),
            ).fetchone()
            start = row["id"] * _ROOM
            _forget_passages(connection, row["id"])
            connection.executemany(
                "INSERT INTO files_passages (rowid, file_name, heading, text, page, line)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    (start + part, file.name, item.heading, item.text, item.page, item.line)
                    for part, item in enumerate(passages, 1)
                ),
            )

    def forget(self, document_ids: Sequence[int]) -> None:
        with self._database.write() as connection:
            _forget(connection, document_ids)

    def search(self, query: str, folder_ids: Sequence[int], limit: int) -> list[Hit]:
        marks = ", ".join("?" * len(folder_ids))
        with self._database.read() as connection:
            rows = connection.execute(
                # A word in the name or heading says more than one in the text.
                "SELECT files_passages.*, files_passages.rowid AS place, file.folder_id"  # noqa: S608
                " FROM files_passages JOIN files_documents AS file"
                f" ON file.id = files_passages.rowid / {_ROOM}"
                f" WHERE files_passages MATCH ? AND file.folder_id IN ({marks})"
                " ORDER BY bm25(files_passages, 3.0, 2.0, 1.0), files_passages.rowid LIMIT ?",
                (query, *folder_ids, limit),
            )
            return [_hit(row) for row in rows]

    def passages(self, document_id: int, first: int, limit: int) -> list[Passage]:
        start = document_id * _ROOM
        with self._database.read() as connection:
            rows = connection.execute(
                "SELECT * FROM files_passages WHERE rowid BETWEEN ? AND ? ORDER BY rowid LIMIT ?",
                (start + first, start + _ROOM - 1, limit),
            )
            return [_passage(row) for row in rows]


def _ids(connection: sqlite3.Connection, folder_id: int) -> list[int]:
    rows = connection.execute("SELECT id FROM files_documents WHERE folder_id = ?", (folder_id,))
    return [row["id"] for row in rows]


def _forget(connection: sqlite3.Connection, document_ids: Sequence[int]) -> None:
    for document_id in document_ids:
        _forget_passages(connection, document_id)
        connection.execute("DELETE FROM files_documents WHERE id = ?", (document_id,))


def _forget_passages(connection: sqlite3.Connection, document_id: int) -> None:
    start = document_id * _ROOM
    connection.execute(
        "DELETE FROM files_passages WHERE rowid BETWEEN ? AND ?", (start, start + _ROOM - 1)
    )


def _folder(row: sqlite3.Row) -> Folder:
    read_at = row["read_at"]
    return Folder.model_validate(
        dict(row) | {"read_at": None if read_at is None else from_storage(read_at)}
    )


def _document(row: sqlite3.Row) -> Document:
    return Document.model_validate(dict(row) | {"changed_at": from_storage(row["changed_at"])})


def _passage(row: sqlite3.Row) -> Passage:
    return Passage(heading=row["heading"], text=row["text"], page=row["page"], line=row["line"])


def _hit(row: sqlite3.Row) -> Hit:
    return Hit(
        folder_id=row["folder_id"],
        document_id=row["place"] // _ROOM,
        file=row["file_name"],
        part=row["place"] % _ROOM,
        passage=_passage(row),
    )
