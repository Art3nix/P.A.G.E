"""The repair module on a real database, with a stand-in for the model and an invented code base."""

import shutil
import subprocess
from argparse import ArgumentParser
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeClock, source

from page.core.config import Settings
from page.core.errors import PageError
from page.core.failures import FAILURES
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.logging import log_failure
from page.core.modules import Modules
from page.core.provider import Message, QuotaError, Role, Stop, ToolCall, ToolSpec
from page.core.registry import Access, Registry, Tool
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.modules.repair import register
from page.modules.repair.agent import MAX_CHANGED, MAX_ROUNDS
from page.modules.repair.models import Issue, IssueDetails, IssueList, NoInput, Outcome, Status
from page.modules.repair.patches import changed_files, make_patch, sensitive_files
from page.modules.repair.service import OFTEN
from page.modules.repair.worker import CLAIM_LASTS, MAX_ATTEMPTS

SHOP = "src/page/modules/shop/service.py"
CODE = {
    "CLAUDE.md": "Keep it small.\n",
    SHOP: "def price(cups: int) -> int:\n    return 100 // cups\n",
    "src/page/modules/shop/migrations/0001_create.sql": "CREATE TABLE shop_teas (id INTEGER);\n",
}
PRIVATE = "the owner's favourite tea"


class FakeCode:
    def __init__(self) -> None:
        self.text = dict(CODE)

    def files(self) -> Mapping[str, str]:
        return self.text


type Answer = Message | PageError | Callable[[], Message]


class FakeModel:
    """Gives the prepared answers in turn. The last one repeats."""

    label = "stand-in"

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.asked: list[list[Message]] = []
        self.tools: list[list[str]] = []

    def ask(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        del stop, on_text
        self.asked.append(list(messages))
        self.tools.append([tool.name for tool in tools])
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, PageError):
            raise answer
        return answer if isinstance(answer, Message) else answer()

    @property
    def results(self) -> list[str]:
        """What the tools told the model."""
        return [message.text for message in self.asked[-1] if message.role is Role.TOOL]


def says(text: str) -> Message:
    return Message(Role.MODEL, text)


def uses(name: str, **arguments: object) -> Message:
    return Message(Role.MODEL, "", (ToolCall(name, arguments),))


FIX = uses("replace_text", file=SHOP, old="100 // cups", new="100 // max(cups, 1)")


def crash(_: NoInput) -> NoInput:
    raise RuntimeError(PRIVATE)


def broken(registry: Registry) -> None:
    registry.add_tool(Tool("broken_run", "Breaks.", Access.READ, NoInput, crash))


class Workshop:
    def __init__(self, folder: Path, clock: FakeClock, model: FakeModel | None) -> None:
        self.clock = clock
        self.code = FakeCode()
        sources = [
            source("repair", lambda registry: register(registry, self.code)),
            source("broken", broken),
        ]
        self.modules = Modules(Settings(data_dir=folder), clock, sources, model)
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)
        self._seconds = 0.0
        FAILURES.take()

    def run(self, action: str, *, approved: bool = False, **arguments: Any) -> Any:
        return self.runner.run(f"repair_{action}", arguments, approved=approved)

    def wish(self, wish: str = "Read recipes aloud", **more: Any) -> Issue:
        return self.run("missing", wish=wish, **more)

    def issues(self, **arguments: Any) -> list[Issue]:
        found = self.run("list", **arguments)
        assert isinstance(found, IssueList)
        return found.issues

    def show(self, issue_id: int = 1) -> IssueDetails:
        return self.run("show", issue_id=issue_id)

    def crash(self) -> None:
        with pytest.raises(PageError):
            self.runner.run("broken_run", {})

    def look(self) -> None:
        self._job("repair_look")

    def work(self) -> None:
        self._job("repair_work")

    def _job(self, name: str) -> None:
        self.modules.active[0].jobs[name].run()

    def notices(self) -> list[str]:
        return [notice.text for notice in self.modules.outbox.undelivered("web")]


type Open = Callable[..., Workshop]


@pytest.fixture
def workshop(tmp_path: Path, clock: FakeClock) -> Open:
    def build(*answers: Answer) -> Workshop:
        return Workshop(tmp_path, clock, FakeModel(*answers) if answers else None)

    return build


# Noticing


def test_a_crash_is_noted_with_its_place_and_without_its_text(workshop: Open) -> None:
    shop = workshop()
    shop.crash()
    shop.crash()
    shop.look()
    [issue] = shop.issues()
    assert (issue.action, issue.code, issue.count) == ("tool.broken_run", "RuntimeError", 2)
    assert (issue.file, issue.function) == ("modules/repair/tests/test_repair.py", "crash")
    database = shop.modules.settings.database_path
    for file in database.parent.glob("page.sqlite3*"):
        assert PRIVATE.encode() not in file.read_bytes()


def test_expected_errors_are_not_problems(workshop: Open) -> None:
    shop = workshop()
    with pytest.raises(PageError):
        shop.show(7)
    shop.look()
    assert shop.issues() == []


def test_failures_are_also_collected_when_a_model_is_asked(workshop: Open) -> None:
    shop = workshop()
    shop.crash()
    assert shop.modules.recall("hello", private=False) == []
    assert len(shop.issues()) == 1


def test_a_module_that_cannot_start_is_noted(tmp_path: Path, clock: FakeClock) -> None:
    def fails(_: Registry) -> None:
        raise KeyError(PRIVATE)

    code = FakeCode()
    sources = [source("bad", fails), source("repair", lambda item: register(item, code))]
    FAILURES.take()
    modules = Modules(Settings(data_dir=tmp_path), clock, sources)
    modules.migrate()
    JobRunner(modules, launch=lambda work: work(), now=lambda: 0).tick()
    found = ToolRunner(modules).run("repair_list", {})
    assert isinstance(found, IssueList)
    assert [(item.action, item.code) for item in found.issues] == [("module.bad", "KeyError")]


def test_the_same_wish_is_counted_once_per_question(workshop: Open) -> None:
    shop = workshop()
    shop.wish(request_key="a")
    shop.wish(request_key="a")
    assert shop.issues()[0].count == 1
    shop.wish("read  recipes aloud.", request_key="b")
    [issue] = shop.issues()
    assert (issue.count, issue.title) == (2, "Read recipes aloud")


# Private wishes


def test_a_private_wish_stays_away_from_models_and_agents(workshop: Open) -> None:
    shop = workshop(FIX, says("Done."))
    wish = shop.wish(PRIVATE, private=True)
    listed = shop.run("list")
    assert (listed.issues, listed.private_wishes_not_shown) == ([], 1)
    for action in ("show", "draft"):
        with pytest.raises(PageError, match="private"):
            shop.run(action, issue_id=wish.id)
    shop.look()
    shop.work()
    assert shop.run("list_private").issues[0].status is Status.OPEN
    closed = shop.run("close", issue_id=wish.id, outcome="ignored")
    assert PRIVATE not in closed.model_dump_json()


def test_the_owner_can_take_out_what_is_private(workshop: Open) -> None:
    shop = workshop(FIX, says("Done."))
    wish = shop.wish(PRIVATE, private=True)
    words: dict[str, Any] = {"issue_id": wish.id, "wish": "Keep a list of teas"}
    with pytest.raises(ApprovalRequiredError, match="Keep a list of teas"):
        shop.run("reword", **words)
    shop.run("reword", approved=True, **words)
    assert [item.title for item in shop.issues()] == ["Keep a list of teas"]
    shop.crash()
    shop.look()
    with pytest.raises(PageError, match="Only a wish"):
        shop.run("reword", approved=True, issue_id=2, wish="Never crash")


def test_the_owners_own_words_wait_for_the_owner(workshop: Open) -> None:
    shop = workshop(FIX, says("Done."))
    shop.modules.refused(f"  order {PRIVATE} ", private=False)
    shop.modules.refused("a private question", private=True)
    [issue] = shop.issues()
    assert (issue.title, issue.own_words) == (f"order {PRIVATE}", True)
    assert shop.run("list").private_wishes_not_shown == 1
    shop.look()
    assert shop.issues()[0].status is Status.OPEN
    shop.run("reword", approved=True, issue_id=issue.id, wish="Order tea")
    shop.look()
    assert shop.issues()[0].status is Status.WAITING


# Choosing what to work on


def test_at_most_one_draft_a_day_is_started_unasked(workshop: Open, clock: FakeClock) -> None:
    shop = workshop(FIX, says("Done."))
    shop.wish()
    shop.crash()
    shop.look()
    # Failures come before wishes.
    assert {item.title: item.status for item in shop.issues()} == {
        "Read recipes aloud": Status.OPEN,
        "tool.broken_run failed with RuntimeError": Status.WAITING,
    }
    shop.work()
    shop.look()
    assert sorted(item.status for item in shop.issues()) == [Status.DRAFTED, Status.OPEN]
    clock.advance(timedelta(days=1))
    shop.look()
    assert Status.OPEN not in {item.status for item in shop.issues()}


def test_model_trouble_must_happen_often(workshop: Open) -> None:
    shop = workshop(says("No."))
    for count in range(1, 4):
        with pytest.raises(PageError):
            shop.runner.run("broken_run", {"wrong": 1})
        shop.look()
        [issue] = shop.issues()
        assert (issue.code, issue.count) == ("input_invalid", count)
        assert (issue.status is Status.WAITING) == (count == 3)


def test_without_a_model_nothing_is_started(workshop: Open) -> None:
    shop = workshop()
    shop.wish()
    shop.look()
    assert shop.issues()[0].status is Status.OPEN
    with pytest.raises(PageError, match="needs a model"):
        shop.run("draft", issue_id=1)


def test_what_comes_back_after_a_fix_is_open_again(workshop: Open) -> None:
    shop = workshop()
    shop.crash()
    shop.look()
    shop.run("close", issue_id=1, outcome=Outcome.FIXED)
    assert (shop.issues(), len(shop.issues(closed=True))) == ([], 1)
    shop.crash()
    shop.look()
    assert shop.issues()[0].status is Status.OPEN
    shop.run("close", issue_id=1, outcome=Outcome.IGNORED)
    shop.crash()
    shop.look()
    assert shop.issues() == []
    assert shop.run("close", issue_id=1, outcome=Outcome.REOPENED).status is Status.OPEN


# Drafting


def test_a_draft_is_a_patch_that_git_applies_and_changes_nothing_here(
    workshop: Open, tmp_path: Path
) -> None:
    new = "tests/unit/test_shop.py"
    shop = workshop(
        uses("find_text", text="cups"),
        uses("read_file", file=SHOP),
        FIX,
        uses("create_file", file=new, text="def test_price() -> None: ..."),
        says("Zero cups crashed."),
    )
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    details = shop.show()
    assert details.issue.status is Status.DRAFTED
    assert details.draft is not None
    assert details.draft.summary == "Zero cups crashed."
    assert details.files == [SHOP, new]
    assert shop.code.text == CODE
    assert "waits for your review" in shop.notices()[0]
    # Now the way that the owner takes.
    copy = tmp_path / "copy"
    for name, text in CODE.items():
        (copy / name).parent.mkdir(parents=True, exist_ok=True)
        (copy / name).write_text(text, encoding="utf-8")
    file = tmp_path / "fix.patch"
    command = shop.modules.command("repair")
    parser = ArgumentParser()
    command.configure(parser)
    options = parser.parse_args(["export", "1", str(file)])
    assert "Nobody has run it yet" in command.run(options)
    with pytest.raises(PageError, match="exists already"):
        command.run(options)
    git = shutil.which("git")
    assert git is not None
    subprocess.run([git, "apply", str(file)], cwd=copy, check=True)  # noqa: S603
    assert "max(cups, 1)" in (copy / SHOP).read_text(encoding="utf-8")
    assert (copy / new).is_file()


@pytest.mark.parametrize(
    ("before", "after"), [("a\nb", "a\nc"), ("a", "a\n"), ("a\n", "a"), ("x\x0cy\n", "x\x0cz\n")]
)
def test_patches_survive_odd_line_ends(tmp_path: Path, before: str, after: str) -> None:
    (tmp_path / "a.py").write_bytes(before.encode())
    (tmp_path / "fix").write_bytes(make_patch({"a.py": before}, {"a.py": after}).encode())
    git = shutil.which("git")
    assert git is not None
    subprocess.run([git, "apply", "fix"], cwd=tmp_path, check=True)  # noqa: S603
    assert (tmp_path / "a.py").read_bytes() == after.encode()


def test_the_agent_gets_the_place_of_a_crash(tmp_path: Path, clock: FakeClock) -> None:
    model = FakeModel(FIX, says("Done."))
    shop = Workshop(tmp_path, clock, model)
    here = Path(__file__).read_text(encoding="utf-8")
    shop.code.text["src/page/modules/repair/tests/test_repair.py"] = here
    shop.crash()
    shop.look()
    shop.work()
    system, question = model.asked[0][:2]
    assert "Keep it small." in system.text
    assert "tool.broken_run" in question.text
    assert "def crash(_: NoInput)" in question.text
    assert PRIVATE not in question.text
    assert "filled in" not in question.text


def test_the_agent_looks_behind_wrong_tool_input(tmp_path: Path, clock: FakeClock) -> None:
    model = FakeModel(FIX, says("Done."))
    shop = Workshop(tmp_path, clock, model)
    shop.code.text["src/page/modules/broken/tools.py"] = 'add("broken_run", "Breaks.")\n'
    shop.code.text["src/page/modules/broken/tests/test_it.py"] = 'run("broken_run")\n'
    for _ in range(OFTEN):
        with pytest.raises(PageError):
            shop.runner.run("broken_run", {PRIVATE: 1})
    shop.look()
    shop.work()
    question = model.asked[0][1].text
    assert "what the model was told or allowed to write" in question
    assert "is added in: src/page/modules/broken/tools.py\n" in question
    assert PRIVATE not in question


def test_the_agent_looks_behind_an_empty_promise(tmp_path: Path, clock: FakeClock) -> None:
    model = FakeModel(FIX, says("Done."))
    shop = Workshop(tmp_path, clock, model)
    for _ in range(OFTEN):
        log_failure("chat.claim", "empty_promise")
    shop.look()
    shop.work()
    assert "it called no tool" in model.asked[0][1].text


@pytest.mark.parametrize(
    ("call", "refusal"),
    [
        (uses("replace_text", file="CLAUDE.md", old="small", new="big"), "Only the owner"),
        (uses("create_file", file="CLAUDE.md", text="x"), "exists"),
        (uses("create_file", file="src/page/../../x.py", text="x"), "below src/page"),
        (uses("create_file", file=".github/workflows/ci.py", text="x"), "below src/page"),
        (
            uses(
                "replace_text",
                file="src/page/modules/shop/migrations/0001_create.sql",
                old="id",
                new="no",
            ),
            "Migrations never change",
        ),
        (uses("replace_text", file=SHOP, old="cups", new="x"), "occurs 2 times"),
        (uses("replace_text", file=SHOP, old="price", new="[removed]"), "hidden text"),
        (uses("read_file", file="/etc/passwd"), "no such file"),
        (uses("read_file", path="x"), "arguments do not fit"),
        (uses("run_shell", command="ls"), "no tool called run_shell"),
    ],
)
def test_the_agent_is_refused(
    tmp_path: Path, clock: FakeClock, call: Message, refusal: str
) -> None:
    model = FakeModel(call, says("I could not."))
    shop = Workshop(tmp_path, clock, model)
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    assert refusal in model.results[-1]
    issue = shop.show().issue
    assert (issue.status, issue.problem) == (
        Status.FAILED,
        "The agent changed nothing. I could not.",
    )


def test_a_draft_stays_small_enough_to_read(tmp_path: Path, clock: FakeClock) -> None:
    calls = tuple(
        ToolCall("create_file", {"file": f"tests/t{number}.py", "text": "x = 1"})
        for number in range(MAX_CHANGED + 1)
    )
    model = FakeModel(Message(Role.MODEL, "", calls), says("Done."))
    shop = Workshop(tmp_path, clock, model)
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    assert "too many files" in model.results[-1]
    assert len(shop.show().files) == MAX_CHANGED


def test_a_change_that_was_only_described_is_asked_for(tmp_path: Path, clock: FakeClock) -> None:
    model = FakeModel(says("I guarded the division."), FIX, says("Now I did."))
    shop = Workshop(tmp_path, clock, model)
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    assert "No file has changed yet" in model.asked[1][-1].text
    draft = shop.show().draft
    assert draft is not None
    assert draft.summary == "Now I did."


def test_invalid_python_goes_back_to_the_agent(tmp_path: Path, clock: FakeClock) -> None:
    spoil = uses("replace_text", file=SHOP, old="100 // cups", new="100 //")
    repair = uses("replace_text", file=SHOP, old="100 //", new="100")
    model = FakeModel(spoil, says("Done."), repair, says("Really done."))
    shop = Workshop(tmp_path, clock, model)
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    assert "not valid Python" in model.asked[2][-1].text
    draft = shop.show().draft
    assert draft is not None
    assert draft.summary == "Really done."


def test_an_agent_that_never_ends_is_stopped(tmp_path: Path, clock: FakeClock) -> None:
    model = FakeModel(uses("find_text", text="cups"))
    shop = Workshop(tmp_path, clock, model)
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    assert len(model.asked) == MAX_ROUNDS
    assert model.tools[-1] == []
    assert "did not get to a result" in shop.show().issue.problem


@pytest.mark.parametrize("error", [QuotaError(), PageError("model_full", "Too long.")])
def test_a_draft_waits_for_the_cloud(workshop: Open, clock: FakeClock, error: PageError) -> None:
    shop = workshop(error, FIX, says("Done."))
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    shop.work()
    assert shop.show().issue.status is Status.WAITING
    assert "cloud model" in shop.show().issue.step
    clock.advance(timedelta(hours=1))
    shop.work()
    assert shop.show().issue.status is Status.DRAFTED


def test_closing_an_issue_stops_its_agent(tmp_path: Path, clock: FakeClock) -> None:
    def closes() -> Message:
        shop.run("close", issue_id=1, outcome="ignored")
        return FIX

    model = FakeModel(closes, says("Done."))
    shop = Workshop(tmp_path, clock, model)
    shop.wish()
    shop.run("draft", issue_id=1)
    shop.work()
    details = shop.show()
    assert (details.issue.status, details.draft) == (Status.IGNORED, None)
    assert shop.notices() == []


def test_interrupted_work_is_tried_again_but_not_forever(workshop: Open, clock: FakeClock) -> None:
    def dies() -> Message:
        raise KeyboardInterrupt

    shop = workshop(dies)
    shop.wish()
    shop.run("draft", issue_id=1)
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(KeyboardInterrupt):
            shop.work()
        shop.work()  # The claim of the dead worker still counts.
        assert shop.show().issue.status is Status.WORKING
        clock.advance(CLAIM_LASTS)
    shop.work()
    assert shop.show().issue.problem == "It was interrupted too often."


def test_asking_again_keeps_the_earlier_draft(workshop: Open) -> None:
    shop = workshop(FIX, says("First."), FIX, says("Second."))
    shop.wish()
    for summary in ("First.", "Second."):
        shop.run("draft", issue_id=1)
        shop.run("draft", issue_id=1)
        shop.work()
        draft = shop.show().draft
        assert draft is not None
        assert draft.summary == summary
    assert len(shop.notices()) == 2


# What the owner sees


def test_changes_to_safety_are_pointed_out() -> None:
    before = {
        "src/page/core/runner.py": "a\n",
        "src/page/modules/tea/tools.py": "x = Access.NEEDS_APPROVAL\n",
        "src/page/modules/tea/models.py": "y\n",
    }
    after = {
        "src/page/core/runner.py": "b\n",
        "src/page/modules/tea/tools.py": "x = Access.ADD\n",
        "src/page/modules/tea/models.py": "z\n",
    }
    patch = make_patch(before, after)
    assert changed_files(patch) == sorted(before)
    assert sensitive_files(patch) == ["src/page/core/runner.py", "src/page/modules/tea/tools.py"]


def test_typed_sentences(workshop: Open) -> None:
    shop = workshop(FIX, says("Zero cups crashed."))
    assert shop.instant.answer("what is wrong with you?").text == "I know of no problems."
    assert shop.instant.answer("wish: read recipes aloud").text == "Noted as issue 1."
    assert "read recipes aloud (open, 1x)" in shop.instant.answer("show your issues").text
    assert "You review it" in shop.instant.answer("fix issue 1").text
    shop.work()
    assert SHOP in shop.instant.answer("show issue 1").text
    assert shop.modules.tiles() == []
    [row] = shop.modules.waiting()
    assert (row.text, row.detail) == ("read recipes aloud", "Issue 1: a drafted fix to review")
    assert shop.modules.sections()[0].lines == [
        "A draft is ready for review: 1. read recipes aloud"
    ]
