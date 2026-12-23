"""Guards the import rules in CLAUDE.md, so a mistake fails the build."""

import ast
from pathlib import Path

import page

SOURCE = Path(page.__file__).parent
OUTSIDE_WORLD = {
    "aiohttp",
    "anthropic",
    "cv2",
    "davey",
    "discord",
    "http",
    "httpx",
    "httpx2",
    "imaplib",
    "mcp",
    "nacl",
    "requests",
    "sherpa_onnx",
    "smtplib",
    "socket",
    "starlette",
    "urllib",
    "uvicorn",
}


def imports_of(source: str) -> set[str]:
    """Return absolute imports. `from a import b` yields `a.b`, since b may be a module."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "use absolute imports"
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def violations(path: Path, source: str) -> list[str]:
    """`path` is relative to src/page."""
    problems: list[str] = []
    area = path.parts[0]
    module = path.parts[1] if area == "modules" and len(path.parts) > 2 else None
    for name in sorted(imports_of(source)):
        parts = name.split(".")
        inner = parts[1:] if parts[0] == "page" else []
        if area in {"core", "modules"}:
            if inner[:1] in (["adapters"], ["scheduler"], ["app"]):
                problems.append(f"{path}: {name} is an outer layer")
            # urllib.parse only takes addresses apart; it connects to nothing.
            if parts[0] in OUTSIDE_WORLD and parts[:2] != ["urllib", "parse"]:
                problems.append(f"{path}: {name} belongs in an adapter")
        if area == "core" and inner[:1] == ["modules"]:
            problems.append(f"{path}: core must not know modules")
        if module and inner[:1] == ["modules"] and inner[1:2] != [module]:
            # Otherwise a broken or missing module would take this one down with it.
            problems.append(f"{path}: {name} imports another module")
        if path.name == "service.py" and (parts[0] == "sqlite3" or name.startswith("page.core.db")):
            problems.append(f"{path}: services must not use the database directly")
    return problems


def test_the_code_follows_the_import_rules() -> None:
    files = sorted(SOURCE.rglob("*.py"))
    assert files
    problems = [
        problem
        for file in files
        for problem in violations(file.relative_to(SOURCE), file.read_text(encoding="utf-8"))
    ]
    assert problems == []


def test_the_guard_catches_each_kind_of_mistake() -> None:
    service = Path("modules/inbox/service.py")
    assert violations(service, "import discord")
    assert violations(service, "from mcp.server import MCPServer")
    assert violations(service, "from page.adapters import cli")
    assert violations(service, "from page.core.db import Database")
    assert violations(service, "from page.modules.memory.service import MemoryService")
    assert violations(service, "import starlette")
    assert violations(Path("core/x.py"), "from page.modules import inbox")
    assert not violations(service, "from page.modules.inbox.models import Note")
