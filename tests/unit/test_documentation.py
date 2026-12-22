"""Keeps docs/architecture.md complete: every file and public name must appear in it."""

import ast
from pathlib import Path

import page

SOURCE = Path(page.__file__).parent
PAGE = Path(__file__).parents[2] / "docs" / "architecture.md"


def public_names(source: str) -> set[str]:
    """Return the top-level functions, classes and constants that other files may use."""
    names: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.TypeAlias):
            names.add(node.name.id)
    return {name for name in names if not name.startswith("_")}


def missing(sources: dict[str, str], text: str) -> list[str]:
    """Look for `file` in a heading, and for each `name` in the section below it."""
    problems: list[str] = []
    sections = text.split("\n### ")[1:]
    for file, source in sources.items():
        section = next((part for part in sections if f"`{file}`" in part.split("\n")[0]), None)
        if section is None:
            problems.append(f"{file} has no section")
            continue
        problems += [
            f"{file}: {name}" for name in sorted(public_names(source)) if f"`{name}`" not in section
        ]
    return problems


def test_the_architecture_page_covers_all_code() -> None:
    sources = {
        file.relative_to(SOURCE).as_posix(): file.read_text(encoding="utf-8")
        for file in sorted(SOURCE.rglob("*.py"))
        if file.name != "__init__.py" and "tests" not in file.relative_to(SOURCE).parts
    }
    assert sources
    assert missing(sources, PAGE.read_text(encoding="utf-8")) == []


def test_the_check_notices_gaps() -> None:
    text = "\n### `a.py`: things\n`known`"
    source = "LIMIT = 1\ndef known(): ...\ndef _private(): ...\ntype Alias = int"
    assert missing({"a.py": source}, text) == ["a.py: Alias", "a.py: LIMIT"]
    assert missing({"b.py": ""}, text) == ["b.py has no section"]
