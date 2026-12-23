"""Reads folders on the disk of this computer. It only reads.

It leaves out what is hidden, what programs made, what looks like it holds passwords, and links,
because a link can lead out of the folder.
"""

import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from page.core.errors import PageError
from page.core.ports import FilePage, FoundFile

MOST_FILES = 20_000
LARGEST_TEXT = 1_000_000
LARGEST_PDF = 30_000_000
PDF_LIMIT_SECONDS = 60
_PDF = ".pdf"
# Files that hold settings or data. Passwords are often in these, so their names are looked at.
_DATA = frozenset({".cfg", ".conf", ".csv", ".ini", ".json", ".toml", ".txt", ".yaml", ".yml"})
_TEXT = _DATA | frozenset(
    re.findall(
        r"\S+",
        """
        .adoc .bat .bib .c .cc .cpp .cs .css .dart .go .gradle .h .hpp .htm .html .java .jl .js
        .jsx .kt .lua .m .markdown .md .org .php .pl .ps1 .py .r .rb .rs .rst .scala .scss .sh .sql
        .svelte .swift .tex .ts .tsx .typ .vue .xml
        """,
    )
)
_TEXT_NAMES = frozenset({"dockerfile", "license", "makefile", "readme"})
_MADE_BY_PROGRAMS = frozenset(
    {"__pycache__", "build", "dist", "node_modules", "site-packages", "target", "vendor", "venv"}
)
_GENERATED = re.compile(r"(?i)(?:package-lock\.json|pnpm-lock\.yaml|.*\.min\.(?:js|css))")
_SECRET = re.compile(
    r"(?i)secret|passw|credential|api[_-]?key|token|login|recovery|private[_-]?key"
)


class LocalFolders:
    def __init__(self, own_folder: Path) -> None:
        """`own_folder` holds P.A.G.E's data and keys, so it is never read."""
        self._own_folder = own_folder.resolve()

    def files(self, folder: str) -> Sequence[FoundFile]:
        root = Path(folder)
        if not root.is_dir():
            raise PageError("folder_missing", f"There is no folder {folder}.")
        if self._is_own(root):
            raise PageError("folder_refused", "P.A.G.E's own data folder holds keys. Not that one.")
        found: list[FoundFile] = []
        try:
            for place, folders, names in os.walk(root, onerror=_stop):
                here = Path(place)
                folders[:] = [name for name in folders if self._enters(here / name)]
                for name in names:
                    file = _look(root, here / name)
                    if file is not None:
                        found.append(file)
                if len(found) > MOST_FILES:
                    raise PageError(
                        "folder_large",
                        f"{folder} has more than {MOST_FILES} files. Name smaller folders in it.",
                    )
        except OSError:
            # Otherwise the files that could not be listed would count as deleted.
            raise PageError("folder_unreadable", f"{folder} cannot be read completely.") from None
        return found

    def read(self, folder: str, name: str) -> Sequence[FilePage]:
        root = Path(folder).resolve()
        path = root / name
        # The files may have changed since they were listed, so look again.
        if path.resolve() != path or not path.is_relative_to(root) or self._is_own(path):
            raise PageError("file_refused", f"{name} is a link, so it is not read.")
        try:
            if path.suffix.lower() == _PDF:
                return _read_pdf(path)
            data = path.read_bytes()
        except OSError:
            raise PageError("file_unavailable", f"{name} cannot be opened.") from None
        if b"\0" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            raise PageError("file_binary", f"{name} does not hold text.")
        return [FilePage(_decode(data))]

    def _enters(self, folder: Path) -> bool:
        name = folder.name
        return not (
            name.startswith(".")
            or name.lower() in _MADE_BY_PROGRAMS
            or folder.is_symlink()
            or folder.resolve() == self._own_folder
        )

    def _is_own(self, path: Path) -> bool:
        return path.resolve().is_relative_to(self._own_folder)


def _stop(error: OSError) -> None:
    """Pass over a folder that belongs to someone else, but not over a disk that has a problem."""
    if not isinstance(error, PermissionError):
        raise error


def _look(root: Path, path: Path) -> FoundFile | None:
    """Describe a file, or return None if P.A.G.E should leave it alone."""
    name, suffix = path.name, path.suffix.lower()
    if name.startswith(".") or _GENERATED.fullmatch(name):
        return None
    if suffix in _DATA and _SECRET.search(path.stem):
        return None
    if suffix == _PDF:
        largest = LARGEST_PDF
    elif suffix in _TEXT or name.lower() in _TEXT_NAMES:
        largest = LARGEST_TEXT
    else:
        return None
    try:
        if path.is_symlink() or not path.is_file():
            return None
        facts = path.stat()
        # A name that is not valid text cannot be stored.
        inner = path.relative_to(root).as_posix().encode().decode()
    except (FileNotFoundError, UnicodeError):
        return None
    if not 0 < facts.st_size <= largest:
        return None
    return FoundFile(inner, facts.st_size, datetime.fromtimestamp(facts.st_mtime, UTC))


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Old Windows files. The few bytes without a meaning become a question mark.
        return data.decode("cp1252", errors="replace")


def _read_pdf(path: Path) -> list[FilePage]:
    """Read a PDF in a process of its own, so that a broken one cannot stop P.A.G.E."""
    try:
        with path.open("rb") as file:
            answer = subprocess.run(  # Always the same command.
                [sys.executable, "-m", "page.adapters.files.pdf"],
                stdin=file,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=PDF_LIMIT_SECONDS,
                check=True,
            ).stdout
        pages = [FilePage(text, number) for number, text in json.loads(answer)]
    except subprocess.TimeoutExpired:
        raise PageError("file_slow", f"{path.name} took too long to read.") from None
    except (subprocess.CalledProcessError, ValueError):
        raise PageError("file_damaged", f"{path.name} is locked or damaged.") from None
    if not pages:
        raise PageError("file_scanned", f"{path.name} has no text. It may be a scan.")
    return pages
