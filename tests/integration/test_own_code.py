from pathlib import Path

from page.adapters.machine.own_code import InstalledCode


def test_it_reads_the_whole_repository() -> None:
    files = InstalledCode().files()
    assert "src/page/core/runner.py" in files
    assert "tests/fakes.py" in files
    assert "docs/architecture.md" in files
    assert "src/page/modules/repair/migrations/0001_create.sql" in files


def test_it_reads_only_code(tmp_path: Path) -> None:
    package = tmp_path / "src" / "page"
    for name in (
        "pyproject.toml",
        ".env",
        "docs/diary.md",
        "docs/decisions.md",
        "src/page/a.py",
        "src/page/.hidden/b.py",
        "src/page/page.sqlite3",
        "tests/t.py",
        "private/c.py",
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x", encoding="utf-8")
    (package / "link.py").symlink_to(tmp_path / ".env")
    assert set(InstalledCode(package).files()) == {
        "src/page/a.py",
        "tests/t.py",
        "docs/decisions.md",
    }


def test_without_the_repository_there_is_only_the_package(tmp_path: Path) -> None:
    package = tmp_path / "lib" / "page"
    package.mkdir(parents=True)
    (package / "a.py").write_text("x", encoding="utf-8")
    assert set(InstalledCode(package).files()) == {"src/page/a.py"}
