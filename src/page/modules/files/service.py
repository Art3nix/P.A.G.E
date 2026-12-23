"""The logic of the files module: a searchable copy of the owner's folders.

The owner names folders on the command line. A job looks at them every few minutes and copies the
text of new and changed files into the database, cut into passages. A question searches the passages
by their words, and every passage says which file and which place it comes from.

What is in the files is private, so cloud models never get it, unless the owner shares a folder.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from page.core.errors import PageError
from page.core.ports import Clock, FolderReader, FoundFile
from page.core.registry import Guidance
from page.modules.files.models import (
    AddFolder,
    ChosenFolder,
    Document,
    FileText,
    Folder,
    FolderList,
    FoundPassage,
    LookResult,
    NoInput,
    Passage,
    ReadFile,
    SearchFiles,
    SearchResult,
)
from page.modules.files.passages import cut

LONGEST_RESULT = 1300
"""Letters of file text in one tool result. The chat cuts off results that are much longer."""
MOST_PER_FILE = 2
"""So that one long file does not hide the others."""
_LOOKED_AT = 30
_WORD = re.compile(r"[^\W_]+")
_COMMON = frozenset(
    _WORD.findall(
        """
        a about all am an and any are as at be been but by can could did do does file
        files find folder folders for from had has have how i if in into is it its me my
        note notes of on or our say says should so tell than that the their them then
        there these they this those to was we were what when where which who why will
        with would write written wrote you your
        """
    )
)


@dataclass(frozen=True)
class Hit:
    """A passage that a search found, and where it is."""

    folder_id: int
    document_id: int
    file: str
    part: int
    passage: Passage


class Files(Protocol):
    """Where the copy is kept."""

    def folders(self) -> list[Folder]: ...

    def add(self, request: AddFolder) -> None: ...

    def share(self, folder_id: int, *, shared: bool) -> None: ...

    def remove(self, folder_id: int) -> None: ...

    def note_look(self, folder_id: int, now: datetime | None, problem: str | None) -> None: ...

    def documents(self, folder_id: int) -> list[Document]: ...

    def save(
        self, folder_id: int, file: FoundFile, passages: Sequence[Passage], problem: str | None
    ) -> None:
        """Replace what is known about a file."""
        ...

    def forget(self, document_ids: Sequence[int]) -> None: ...

    def search(self, query: str, folder_ids: Sequence[int], limit: int) -> list[Hit]:
        """The passages that fit best, best first."""
        ...

    def passages(self, document_id: int, first: int, limit: int) -> list[Passage]: ...


class FileService:
    def __init__(self, reader: FolderReader, files: Files, clock: Clock) -> None:
        self._reader = reader
        self._files = files
        self._clock = clock

    def add_folder(self, request: AddFolder) -> LookResult:
        """Let P.A.G.E read a folder, and read it at once."""
        self._reader.files(request.path)  # Refuses a folder that cannot be read.
        self._files.add(request)
        return self.look_at(self._folder(request.name))

    def share(self, request: ChosenFolder, *, shared: bool) -> None:
        """Say whether cloud models may see a folder."""
        self._files.share(self._folder(request.name).id, shared=shared)

    def remove(self, request: ChosenFolder) -> None:
        """Forget a folder and the copy of its text. The files themselves stay."""
        self._files.remove(self._folder(request.name).id)

    def folders(self, request: NoInput) -> FolderList:
        del request
        return FolderList(folders=self._files.folders())

    def unread(self) -> list[str]:
        """Why each file that could not be read was not."""
        return [
            f"{folder.name}: {document.problem}"
            for folder in self._files.folders()
            for document in self._files.documents(folder.id)
            if document.problem
        ]

    def look(self) -> None:
        """Read what is new or changed in every folder."""
        for folder in self._files.folders():
            self.look_at(folder)

    def look_at(self, folder: Folder) -> LookResult:
        """Read what is new or changed in one folder. Each file is saved on its own."""
        try:
            found = self._reader.files(folder.path)
        except PageError as error:
            # It may be on a disk that is not connected now. What was read stays usable.
            self._files.note_look(folder.id, None, error.message)
            return LookResult()
        known = {document.name: document for document in self._files.documents(folder.id)}
        names = {file.name for file in found}
        gone = [document.id for name, document in known.items() if name not in names]
        if gone:
            self._files.forget(gone)
        result = LookResult(gone=len(gone))
        for file in found:
            document = known.get(file.name)
            if document and (document.size, document.changed_at) == (file.size, file.changed_at):
                continue
            if self._read(folder, file):
                result.read += 1
            else:
                result.unread += 1
        self._files.note_look(folder.id, self._clock.now(), None)
        return result

    def search(self, request: SearchFiles) -> SearchResult:
        return self._search(request, self._files.folders())

    def search_shared(self, request: SearchFiles) -> SearchResult:
        """Search only what cloud models may see."""
        return self._search(request, self._shared())

    def read(self, request: ReadFile) -> FileText:
        return self._read_part(request, self._files.folders())

    def read_shared(self, request: ReadFile) -> FileText:
        return self._read_part(request, self._shared())

    def guidance(self) -> Guidance | None:
        """Tell the model when to look, and to say where an answer comes from."""
        folders = self._files.folders()
        if not folders:
            return None
        shared = [folder.name for folder in folders if folder.shared]
        # This text goes to cloud models too, so it names only folders that they may see.
        where = f" files_search_shared looks only in: {', '.join(shared)}." if shared else ""
        return Guidance(
            "You can search the owner's own notes, documents and project folders with files_search."
            f"{where} Do so when a question is about something that the owner wrote, decided,"
            " planned or keeps. Answer only from the passages that you get, and name the source of"
            " what you say in brackets, such as (plan.md, line 12). If they do not answer the"
            " question, try once with other words, then say that you did not find it."
        )

    def _shared(self) -> list[Folder]:
        return [folder for folder in self._files.folders() if folder.shared]

    def _folder(self, name: str) -> Folder:
        return _named(name, self._files.folders())

    def _read(self, folder: Folder, file: FoundFile) -> bool:
        try:
            passages = cut(file.name, self._reader.read(folder.path, file.name))
        except PageError as error:
            if error.code == "file_unavailable":
                # No file has this size, so the next look tries it again.
                file = FoundFile(file.name, -1, file.changed_at)
            self._files.save(folder.id, file, [], error.message)
            return False
        self._files.save(folder.id, file, passages, None)
        return True

    def _search(self, request: SearchFiles, folders: Sequence[Folder]) -> SearchResult:
        if not folders:
            raise PageError(
                "files_none",
                "There is no folder to search. The owner can add one with `page files add`.",
            )
        if request.folder:
            folders = [_named(request.folder, folders)]
        names = {folder.id: folder.name for folder in folders}
        hits = self._files.search(_query(request.words), list(names), _LOOKED_AT)
        passages: list[FoundPassage] = []
        per_file: dict[int, int] = {}
        room = LONGEST_RESULT
        for hit in hits:
            size = len(hit.passage.text)
            if per_file.get(hit.document_id, 0) == MOST_PER_FILE or size > room:
                continue
            per_file[hit.document_id] = per_file.get(hit.document_id, 0) + 1
            room -= size
            file = f"{names[hit.folder_id]}/{hit.file}"
            passages.append(
                FoundPassage(
                    source=_source(file, hit.passage),
                    file=file,
                    part=hit.part,
                    heading=hit.passage.heading,
                    text=hit.passage.text,
                )
            )
        return SearchResult(passages=passages, note=_note(folders))

    def _read_part(self, request: ReadFile, folders: Sequence[Folder]) -> FileText:
        folder_name, _, name = request.file.partition("/")
        folder = _named(folder_name, folders)
        document = next(
            (item for item in self._files.documents(folder.id) if item.name == name), None
        )
        if document is None:
            raise PageError("file_unknown", f"There is no file {request.file}. Search first.")
        if document.problem:
            raise PageError("file_unread", document.problem)
        passages = self._files.passages(document.id, request.part, 20)
        if not passages:
            raise PageError("file_ended", f"{request.file} has no part {request.part}.")
        texts: list[str] = []
        for passage in passages:
            if texts and sum(map(len, texts)) + len(passage.text) > LONGEST_RESULT:
                break
            texts.append(passage.text)
        following = request.part + len(texts)
        more = self._files.passages(document.id, following, 1)
        return FileText(
            source=_source(request.file, passages[0]),
            text="\n\n".join(texts),
            next_part=following if more else None,
        )


def _named(name: str, folders: Sequence[Folder]) -> Folder:
    folder = next((item for item in folders if item.name.casefold() == name.casefold()), None)
    if folder is None:
        raise PageError("folder_unknown", f"There is no folder called {name}.")
    return folder


def _query(words: str) -> str:
    """Any of the words may match. Passages with more of them, or with rarer ones, come first."""
    found = list(dict.fromkeys(word.casefold() for word in _WORD.findall(words)))
    telling = [word for word in found if word not in _COMMON] or found
    if not telling:
        raise PageError("files_no_words", "Search for at least one word.")
    # In quotes, or words such as "not" would be commands.
    return " OR ".join(f'"{word}"' for word in telling)


def _source(file: str, passage: Passage) -> str:
    place = f"line {passage.line}" if passage.page is None else f"page {passage.page}"
    return f"{file}, {place}"


def _note(folders: Sequence[Folder]) -> str:
    notes = [
        f"{folder.name} cannot be read now, so this may be out of date."
        for folder in folders
        if folder.problem
    ]
    if any(folder.read_at is None for folder in folders):
        notes.append("Some folders are still being read for the first time.")
    unread = sum(folder.unread for folder in folders)
    if unread:
        notes.append(f"{unread} files could not be read. `page files list` names them.")
    return " ".join(notes)
