"""Reads real folders and real PDF files."""

import os
from pathlib import Path

import pytest
from fake_pdf import make_pdf

from page.adapters.files import local
from page.adapters.files.local import LocalFolders
from page.core.errors import PageError


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "notes"
    path.mkdir()
    return path


@pytest.fixture
def reader(tmp_path: Path) -> LocalFolders:
    own = tmp_path / "own"
    own.mkdir()
    (own / "actions.json").write_text("{}")
    return LocalFolders(own)


def put(folder: Path, name: str, content: str | bytes = "text") -> None:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


def test_what_it_lists(folder: Path, reader: LocalFolders, tmp_path: Path) -> None:
    wanted = ["plan.md", "shop/prices.csv", "shop/src/main.py", "README", "leaflet.PDF"]
    others = [
        ".env", ".git/config.txt", "node_modules/a/index.js", "photo.jpg", "empty.md",
        "my passwords.txt", "client_secret.json", "package-lock.json", "app.min.js",
    ]  # fmt: skip
    for name in [*wanted, *others]:
        put(folder, name, "" if name == "empty.md" else "text")
    put(tmp_path, "outside.md")
    (folder / "link.md").symlink_to(tmp_path / "outside.md")
    (folder / "linked").symlink_to(tmp_path)
    assert sorted(file.name for file in reader.files(str(folder))) == sorted(wanted)


def test_own_data_is_never_read(folder: Path, reader: LocalFolders, tmp_path: Path) -> None:
    put(folder, "plan.md")
    assert [file.name for file in reader.files(str(tmp_path))] == ["notes/plan.md"]
    with pytest.raises(PageError, match="holds keys"):
        reader.files(str(tmp_path / "own"))
    with pytest.raises(PageError) as refused:
        reader.read(str(tmp_path), "own/actions.json")
    assert refused.value.code == "file_refused"


def test_nothing_outside_is_read(folder: Path, reader: LocalFolders, tmp_path: Path) -> None:
    put(tmp_path, "outside.md")
    (folder / "link.md").symlink_to(tmp_path / "outside.md")
    for name in ("link.md", "../outside.md", str(tmp_path / "outside.md")):
        with pytest.raises(PageError) as refused:
            reader.read(str(folder), name)
        assert refused.value.code == "file_refused"


@pytest.mark.parametrize(
    "content", ["Kč žluť".encode(), "\ufeffKč žluť".encode(), "Kč žluť".encode("utf-16")]
)
def test_text_encodings(folder: Path, reader: LocalFolders, content: bytes) -> None:
    put(folder, "a.txt", content)
    [page] = reader.read(str(folder), "a.txt")
    assert (page.text.removeprefix("\ufeff"), page.number) == ("Kč žluť", None)


def test_pdf(folder: Path, reader: LocalFolders) -> None:
    put(folder, "a.pdf", make_pdf("First page", "", "The deposit is two rents"))
    pages = reader.read(str(folder), "a.pdf")
    assert [(page.number, page.text.strip()) for page in pages] == [
        (1, "First page"),
        (3, "The deposit is two rents"),
    ]


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("scan.pdf", make_pdf(""), "file_scanned"),
        ("broken.pdf", b"not a pdf", "file_damaged"),
        ("binary.txt", b"a\0b", "file_binary"),
    ],
)
def test_files_that_cannot_be_read(
    folder: Path, reader: LocalFolders, name: str, content: bytes, code: str
) -> None:
    put(folder, name, content)
    with pytest.raises(PageError) as refused:
        reader.read(str(folder), name)
    assert refused.value.code == code


def test_problems_with_a_folder(
    folder: Path, reader: LocalFolders, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(PageError, match="no folder"):
        reader.files(str(folder / "gone"))
    with pytest.raises(PageError) as gone:
        reader.read(str(folder), "gone.md")
    assert gone.value.code == "file_unavailable"
    put(folder, "a.md")
    put(folder, "b.md")
    monkeypatch.setattr(local, "MOST_FILES", 1)
    with pytest.raises(PageError, match="more than 1"):
        reader.files(str(folder))


@pytest.mark.skipif(os.geteuid() == 0, reason="nothing is closed to root")
def test_a_closed_folder_inside_is_passed_over(folder: Path, reader: LocalFolders) -> None:
    put(folder, "a.md")
    put(folder, "closed/b.md")
    (folder / "closed").chmod(0)
    try:
        assert [file.name for file in reader.files(str(folder))] == ["a.md"]
    finally:
        (folder / "closed").chmod(0o700)
