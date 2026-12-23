"""Turns changed files into a patch that `git apply` reads, and checks what it touches."""

import ast
import re
from collections.abc import Iterator, Mapping
from difflib import unified_diff
from itertools import pairwise

_CHANGED = re.compile(r"^diff --git a/(\S+) b/\S+$", re.MULTILINE)
_NO_NEWLINE = "\\ No newline at end of file\n"
_SENSITIVE = (
    "CLAUDE.md",
    "src/page/app.py",
    "src/page/adapters/discord/access.py",
    "src/page/adapters/files/",
    "src/page/adapters/internet/fetch.py",
    "src/page/adapters/keys.py",
    "src/page/adapters/laptop/",
    "src/page/adapters/machine/",
    "src/page/adapters/mail/",
    "src/page/adapters/web/access.py",
    "src/page/adapters/web/server.py",
    "src/page/core/chat.py",
    "src/page/core/db.py",
    "src/page/core/failures.py",
    "src/page/core/logging.py",
    "src/page/core/redact.py",
    "src/page/core/router.py",
    "src/page/core/runner.py",
    "src/page/modules/actions/",
    "src/page/modules/laptop/",
    "src/page/modules/repair/",
    "tests/unit/test_architecture.py",
)
"""Where the rules about approval, privacy, access and starting programs are enforced."""
_SENSITIVE_WORDS = re.compile(
    r"^[+-].*(?:\bAccess\.|\bprivate\b|\bapproved\b|subprocess|\beval\(|\bexec\(|os\.system)",
    re.MULTILINE,
)
"""Changed lines like these can loosen a rule in any other file."""


def make_patch(before: Mapping[str, str], after: Mapping[str, str]) -> str:
    """The difference between two sets of files. A file that is only in `after` is new."""
    return "".join(
        part
        for name in sorted(after)
        if before.get(name) != after[name]
        for part in _difference(name, before.get(name), after[name])
    )


def changed_files(patch: str) -> list[str]:
    return _CHANGED.findall(patch)


def sensitive_files(patch: str) -> list[str]:
    """The changed files that keep P.A.G.E safe or private, so that a person looks twice."""
    starts = [match.start() for match in _CHANGED.finditer(patch)]
    found: list[str] = []
    for start, end in pairwise([*starts, len(patch)]):
        part = patch[start:end]
        [name] = changed_files(part)
        if name.startswith(_SENSITIVE) or _SENSITIVE_WORDS.search(part):
            found.append(name)
    return found


def mistakes(files: Mapping[str, str]) -> list[str]:
    """Python files that Python cannot read. Nothing is run."""
    found: list[str] = []
    for name, text in files.items():
        if name.endswith(".py"):
            try:
                ast.parse(text)
            except (SyntaxError, ValueError, RecursionError) as error:
                line = error.lineno if isinstance(error, SyntaxError) else None
                found.append(f"{name}, line {line or '?'}: this is not valid Python")
    return found


def _difference(name: str, before: str | None, after: str) -> Iterator[str]:
    yield f"diff --git a/{name} b/{name}\n"
    if before is None:
        yield "new file mode 100644\n"
    for line in unified_diff(
        _lines(before or ""),
        _lines(after),
        "/dev/null" if before is None else f"a/{name}",
        f"b/{name}",
    ):
        yield line if line.endswith("\n") else f"{line}\n{_NO_NEWLINE}"


def _lines(text: str) -> list[str]:
    """Split at line feeds only, as Git does. `splitlines` knows more kinds of line ends."""
    return [line for line in re.split(r"(?<=\n)", text) if line]
