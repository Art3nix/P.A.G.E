"""Reads P.A.G.E's own source code, for drafting repairs. It never writes."""

from collections.abc import Iterator, Mapping
from pathlib import Path

import page
from page.core.errors import PageError

_KINDS = {".py", ".sql", ".js", ".css", ".html"}
_BESIDE_THE_CODE = ("CLAUDE.md", "docs/architecture.md", "docs/decisions.md")
"""Named one by one, so that private notes in the same folder are never read."""
_LARGEST = 300_000


class InstalledCode:
    def __init__(self, package: Path | None = None) -> None:
        """`package` is the folder `src/page`."""
        self._package = package or Path(page.__file__).parent

    def files(self) -> Mapping[str, str]:
        try:
            return {name: path.read_text(encoding="utf-8") for name, path in self._paths()}
        except (OSError, UnicodeDecodeError):
            raise PageError("repair_no_code", "P.A.G.E cannot read its own code.") from None

    def _paths(self) -> Iterator[tuple[str, Path]]:
        yield from _below(self._package, "src/page")
        root = self._package.parents[1]
        if self._package != root / "src" / "page" or not (root / "pyproject.toml").is_file():
            return  # Installed without its repository: the tests and documents are not there.
        yield from _below(root / "tests", "tests")
        for name in _BESIDE_THE_CODE:
            if _is_plain(root / name):
                yield name, root / name


def _below(folder: Path, name: str) -> Iterator[tuple[str, Path]]:
    for path in sorted(folder.rglob("*")):
        inner = path.relative_to(folder)
        hidden = any(part.startswith((".", "__pycache__")) for part in inner.parts)
        if path.suffix in _KINDS and not hidden and _is_plain(path):
            yield f"{name}/{inner.as_posix()}", path


def _is_plain(path: Path) -> bool:
    return path.is_file() and not path.is_symlink() and path.stat().st_size <= _LARGEST
