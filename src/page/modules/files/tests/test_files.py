"""The files module with invented folders that are only in memory."""

from argparse import ArgumentParser
from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeClock, FakeModel

from page.core.chat import Chat
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.modules import Modules, ModuleSource
from page.core.ports import FilePage, FoundFile
from page.core.provider import Message, Role, ToolCall
from page.core.registry import Register, Registry
from page.core.router import Router
from page.core.runner import ToolRunner
from page.modules.files import register
from page.modules.files.passages import LONGEST_PASSAGE, cut

PLAN = """# Tea shop

An idea from last summer.

## Pricing

We decided that a pot costs 4 euros, because the café next door takes 5.

## Opening

In May, if the lease is signed.
"""


class FakeFolders:
    """Folders by path. A file is a text, a list of pages, or a problem."""

    def __init__(self, clock: FakeClock) -> None:
        self.folders: dict[str, dict[str, str | list[str] | PageError]] = {}
        self.reads: list[str] = []
        self._clock = clock
        self._seen: dict[tuple[str, str], tuple[object, FoundFile]] = {}

    def files(self, folder: str) -> list[FoundFile]:
        if folder not in self.folders:
            raise PageError("folder_missing", f"There is no folder {folder}.")
        return [self._file(folder, name, item) for name, item in self.folders[folder].items()]

    def read(self, folder: str, name: str) -> list[FilePage]:
        self.reads.append(name)
        content = self.folders[folder][name]
        if isinstance(content, PageError):
            raise content
        if isinstance(content, str):
            return [FilePage(content)]
        return [FilePage(text, number) for number, text in enumerate(content, 1)]

    def _file(self, folder: str, name: str, content: object) -> FoundFile:
        """The time changes together with the content."""
        before = self._seen.get((folder, name))
        if before is None or before[0] != content:
            before = content, FoundFile(name, len(str(content)), self._clock.now())
            self._seen[folder, name] = before
        return before[1]


class Desk:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.clock = clock
        self.disk = FakeFolders(clock)
        self.disk.folders = {
            "/notes": {
                "plan.md": PLAN,
                "lease.pdf": ["Between the parties", "The deposit is two monthly rents."],
                "scan.pdf": PageError("file_scanned", "scan.pdf has no text. It may be a scan."),
            },
            "/shop": {"src/till.py": "def add_tax(price):\n    return price * 1.21\n"},
        }

        def load() -> Register:
            def with_fake(registry: Registry) -> None:
                register(registry, self.disk)

            return with_fake

        settings = Settings(data_dir=folder)
        self.modules = Modules(settings, clock, [ModuleSource("files", load)])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)
        self.parser = ArgumentParser()
        self.modules.command("files").configure(self.parser)

    def say(self, sentence: str) -> str:
        reply = self.instant.answer(sentence)
        assert reply.tool is not None, sentence
        return reply.text

    def page(self, *words: str) -> str:
        return self.modules.command("files").run(self.parser.parse_args(words))

    def add(self, path: str, *more: str) -> str:
        return self.page("add", path, *more)

    def look(self) -> None:
        self.clock.advance(timedelta(minutes=5))
        JobRunner(self.modules, launch=lambda work: work(), now=lambda: 0).tick()

    def sources(self, words: str, tool: str = "files_search") -> list[str]:
        found = self.runner.run(tool, {"words": words}).model_dump()
        return [item["source"] for item in found["passages"]]

    def chat(self, local: FakeModel | None = None, cloud: FakeModel | None = None) -> Chat:
        router = Router(self.modules.database, self.clock, local, cloud, cloud)
        return Chat(self.modules, self.runner, self.instant, router, start=lambda work: work())


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    desk = Desk(tmp_path, clock)
    # The command makes paths absolute, and on this system these are.
    assert desk.add("/notes") == "notes: 2 files read, 1 could not be read"
    return desk


def test_an_answer_names_its_source(desk: Desk) -> None:
    answer = desk.say("what do my notes say about pricing")
    assert answer.startswith(
        "notes/plan.md, line 5:\n## Pricing\n\nWe decided that a pot costs 4 euros"
    )
    assert "1 files could not be read" in answer
    assert "notes/lease.pdf, page 2:" in desk.say("find deposit in my files")
    assert "nothing about that" in desk.say("search my files for zeppelin")


def test_word_forms_accents_and_odd_signs(desk: Desk) -> None:
    assert desk.sources("price costing cafe")[0] == "notes/plan.md, line 5"
    assert desk.sources('NOT "deposits" AND (') == ["notes/lease.pdf, page 2"]
    with pytest.raises(PageError, match="at least one word"):
        desk.sources("?!")


def test_changes_are_noticed(desk: Desk) -> None:
    notes = desk.disk.folders["/notes"]
    desk.disk.reads.clear()
    desk.look()
    assert desk.disk.reads == []
    notes["plan.md"] = "The pot is 6 euros now."
    del notes["lease.pdf"]
    desk.look()
    assert desk.disk.reads == ["plan.md"]
    assert desk.sources("pot euros café deposit") == ["notes/plan.md, line 1"]


def test_a_file_that_could_not_be_opened_is_tried_again(desk: Desk) -> None:
    notes = desk.disk.folders["/notes"]
    notes["new.md"] = PageError("file_unavailable", "new.md cannot be opened.")
    desk.look()
    assert "notes: new.md cannot be opened." in desk.page("list")
    desk.disk.reads.clear()
    desk.look()
    assert desk.disk.reads == ["new.md"]


def test_a_folder_that_is_gone_keeps_its_copy(desk: Desk) -> None:
    notes = desk.disk.folders.pop("/notes")
    desk.look()
    answer = desk.say("search my notes for deposit")
    assert "page 2" in answer
    assert "notes cannot be read now, so this may be out of date" in answer
    desk.disk.folders["/notes"] = notes
    desk.look()
    assert "out of date" not in desk.say("search my notes for deposit")


def test_reading_on(desk: Desk) -> None:
    desk.disk.folders["/notes"]["long.md"] = "\n\n".join(
        f"Chapter {number} " + "word " * 80 for number in range(10)
    )
    desk.look()
    part: int | None = 1
    texts: list[str] = []
    while part is not None:
        read = desk.runner.run("files_read", {"file": "notes/long.md", "part": part}).model_dump()
        assert len(read["text"]) < 1500
        texts.append(read["text"])
        part = read["next_part"]
    assert all(f"Chapter {number} " in "".join(texts) for number in range(10))
    for file, reason in (("notes/no.md", "no file"), ("notes/scan.pdf", "scan"), ("x/y", "folder")):
        with pytest.raises(PageError, match=reason):
            desk.runner.run("files_read", {"file": file})


def test_only_shared_folders_reach_the_cloud(desk: Desk) -> None:
    with pytest.raises(PageError, match="no folder to search"):
        desk.sources("deposit", "files_search_shared")
    desk.add("/shop", "--cloud", "--name", "till")
    assert desk.sources("price deposit", "files_search_shared") == ["till/src/till.py, line 1"]
    with pytest.raises(PageError, match="no folder called notes"):
        desk.runner.run("files_read_shared", {"file": "notes/plan.md"})
    cloud = FakeModel("cloud")
    desk.chat(cloud=cloud).send("what did I decide about pricing?", "1")
    assert cloud.offered == {"files_search_shared", "files_read_shared"}
    assert "notes" not in "".join(item.text for item in cloud.heard).replace("own notes", "")
    desk.page("cloud", "till", "no")
    with pytest.raises(PageError):
        desk.sources("price", "files_search_shared")


def test_a_local_model_gets_the_passage_and_the_cloud_never_does(desk: Desk) -> None:
    call = ToolCall("files_search", {"words": "pricing price cost"})
    local = FakeModel(
        "local",
        Message(Role.MODEL, "", calls=(call,)),
        Message(Role.MODEL, "A pot costs 4 euros (notes/plan.md, line 7)."),
    )
    cloud = FakeModel("cloud")
    chat = desk.chat(local, cloud)
    chat.send("what did I decide about pricing?", "1")
    assert any("4 euros" in item.text for item in local.heard if item.role is Role.TOOL)
    # Shown even if the model does not say where it got this.
    assert "Used files_search: notes/plan.md, line 5" in [line.text for line in chat.view().lines]
    local.broken = True
    chat.send("and what else?", "2")
    assert not any("4 euros" in item.text for item in cloud.heard)


def test_the_command(desk: Desk) -> None:
    assert desk.say("which folders can you read") == "- notes: 3 files, 1 of them unreadable"
    assert "scan" in desk.page("list")
    for words, reason in (
        (("/notes",), "already"),
        (("/nowhere",), "no folder"),
        (("/shop", "--name", "a/b"), "A name has"),
    ):
        with pytest.raises(PageError, match=reason):
            desk.add(*words)
    desk.disk.folders["/notes"]["new.md"] = "Zeppelin"
    assert "4 files" in desk.page("read")
    desk.page("remove", "Notes")
    assert desk.say("show my folders").startswith("None yet")
    assert desk.modules.guidance() == []
    with desk.modules.database.read() as connection:
        assert connection.execute("SELECT count(*) FROM files_passages").fetchone()[0] == 0


def test_cutting() -> None:
    code = "# Setup\n```sh\n# not a heading\nrun\n```\n"
    [passage] = cut("a.md", [FilePage(code)])
    assert (passage.heading, passage.line) == ("Setup", 1)
    assert cut("a.py", [FilePage("# comment\nx = 1")])[0].heading == ""
    long = cut("a.txt", [FilePage("start\n" + "word " * 500 + "\n" + "x" * 1500)])
    assert all(0 < len(item.text) <= LONGEST_PASSAGE for item in long)
    assert "".join(item.text for item in long).count("word") == 500
    assert cut("a.md", [FilePage(" \n\n")]) == []
