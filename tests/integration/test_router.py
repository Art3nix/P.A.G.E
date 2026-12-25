"""Which model answers, and what the cloud may never see. Both models are stand-ins."""

import json
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import pytest
from fake_gemini import KEY, FakeGemini, calls, gemini, quota, says
from fake_ollama import MODEL, FakeOllama, call, running, text
from fakes import FakeClock, source
from pydantic import BaseModel

from page.adapters.models.gemini import KEY_NAME, GeminiProvider, read_key, save_key
from page.adapters.models.ollama import OllamaProvider
from page.app import build_router, check_models
from page.core.chat import Chat, ChatView, Who
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules
from page.core.phrases import Phrase
from page.core.provider import Message, Role, Stop
from page.core.registry import Access, Guidance, Registry, Tool
from page.core.router import ASSUMED_STRONG_LIMIT, Mode, Router
from page.core.runner import ToolRunner

SECRET = "the owner has a cold"  # noqa: S105


class Nothing(BaseModel):
    pass


class Note(BaseModel):
    text: str = ""
    private: bool = False


class World:
    """A chat with one module that has a private tool, an open tool and changing guidance."""

    def __init__(
        self, folder: Path, clock: FakeClock, local: FakeOllama, cloud: FakeGemini
    ) -> None:
        self.local = local
        self.cloud = cloud
        self.guidance: Guidance | None = None
        self.notes: list[Note] = []
        self.modules = Modules(Settings(data_dir=folder), clock, [source("diary", self.register)])
        self.modules.migrate()
        self.fast = GeminiProvider(cloud.url, "gemini-fast", KEY)
        self.strong = GeminiProvider(cloud.url, "gemini-strong", KEY)
        self.ollama = OllamaProvider(local.url, MODEL)
        self.use(Router(self.modules.database, clock, self.ollama, self.fast, self.strong))
        self._count = 0

    def use(self, router: Router) -> None:
        self.router = router
        runner = ToolRunner(self.modules)
        instant = InstantRoute(self.modules, runner)
        self.chat = Chat(self.modules, runner, instant, router, start=lambda work: work())

    def register(self, registry: Registry) -> None:
        def add(note: Note) -> Note:
            self.notes.append(note)
            return Note(text="kept")

        def think(_: Nothing) -> Nothing:
            self.guidance = Guidance("Think hard.", strong=True)
            return Nothing()

        def read(_: Nothing) -> Note:
            return Note(text=SECRET)

        registry.add_tool(Tool("diary_read", "Read.", Access.READ, Nothing, read, private=True))
        registry.add_tool(Tool("diary_note", "Note.", Access.ADD, Note, add))
        registry.add_tool(Tool("diary_think", "Think.", Access.ADD, Nothing, think))
        registry.add_phrase(Phrase("diary_read", ("read my diary",), reading, "read my diary"))
        registry.add_guidance(lambda: self.guidance)

    def say(self, message: str) -> ChatView:
        self._count += 1
        self.chat.send(message, str(self._count))
        return self.chat.view()

    def local_says(self, *replies: object) -> None:
        waiting = [*replies]
        self.local.brain = lambda _: waiting.pop(0)  # type: ignore[assignment, return-value]


@pytest.fixture
def world(tmp_path: Path, clock: FakeClock) -> Generator[World]:
    with running(FakeOllama(lambda _: text("Local."))) as local, gemini(FakeGemini()) as cloud:
        yield World(tmp_path, clock, local, cloud)


def reading(note: Note) -> str:
    return note.text


def last(view: ChatView) -> tuple[str, str | None]:
    return view.lines[-1].text, view.lines[-1].route


def test_the_local_model_comes_first(world: World) -> None:
    view = world.say("hello")
    assert last(view) == ("Local.", "local, stand-in")
    assert view.lines[-1].reason == "local comes first"
    assert world.cloud.requests == []


def test_the_cloud_takes_over_when_ollama_is_gone(world: World) -> None:
    world.local.models = []
    world.cloud.replies = [says("Cloud", "y.")]
    view = world.say("hello")
    assert last(view) == ("Cloudy.", "cloud, gemini-fast")
    assert view.lines[-1].reason == "the first choice did not work"
    assert len(view.lines) == 2


def test_two_invalid_calls_move_the_question_to_the_cloud(world: World) -> None:
    wrong = call(("no_such_tool", {}))
    world.local_says(wrong, wrong)
    world.cloud.replies = [calls(("diary_note", {"text": "tea"})), says("Noted.")]
    assert last(world.say("note tea")) == ("Noted.", "cloud, gemini-fast")
    assert [note.text for note in world.notes] == ["tea"]


def test_the_cloud_uses_tools_in_the_form_that_it_wants(world: World) -> None:
    world.router.set_mode(Mode.CLOUD)
    two = [("diary_note", {"text": "one"}), ("diary_note", {"text": "two"})]
    world.cloud.replies = [calls(*two), says("Both."), says("Yes.")]
    view = world.say("note one and two")
    assert last(view) == ("Both.", "cloud, gemini-fast")
    assert view.lines[-1].reason == "you chose the cloud"
    assert last(world.say("really?")) == ("Yes.", "cloud, gemini-fast")
    assert [note.text for note in world.notes] == ["one", "two"]
    assert world.cloud.requests[0]["store"] is False
    declared = world.cloud.requests[0]["tools"][0]["functionDeclarations"]
    assert {tool["name"] for tool in declared} == {"diary_note", "diary_think"}


def test_a_problem_in_the_chosen_cloud_is_shown(world: World) -> None:
    world.router.set_mode(Mode.CLOUD)
    world.cloud.refusal = (500, {})
    view = world.say("hello")
    assert view.lines[-1].who is Who.PROBLEM
    assert "status 500" in view.lines[-1].text
    assert world.local.requests == []


def test_local_only_means_local_only(world: World) -> None:
    world.router.set_mode(Mode.LOCAL)
    world.guidance = Guidance("Think.", strong=True)
    world.local.models = []
    assert "does not have" in world.say("hello").lines[-1].text
    assert world.cloud.requests == []


def test_some_conversations_need_the_strong_model(world: World) -> None:
    world.local_says(call(("diary_think", {})))
    world.cloud.replies = [says("Deep.")]
    view = world.say("let us think")
    assert last(view) == ("Deep.", "cloud, gemini-strong")
    assert view.lines[-1].reason == "this needs a stronger model"
    assert "Think hard." in json.dumps(world.cloud.requests[0]["systemInstruction"])


def test_a_used_up_day_leads_back_to_the_local_model(world: World, clock: FakeClock) -> None:
    world.router.set_mode(Mode.CLOUD)
    world.cloud.refusal = (429, quota("PerDay", 20))
    view = world.say("hello")
    assert last(view) == ("Local.", "local, stand-in")
    assert view.lines[-1].reason == "the free cloud quota is used up"
    assert world.cloud.models == ["gemini-fast", "gemini-strong"]
    fast = world.router.usage()[0]
    assert (fast.used, fast.limit) == (1, 20)
    # 2030-01-01 12:00 UTC is 04:00 in California, so the next day starts at 08:00 UTC.
    assert fast.blocked_until is not None
    assert fast.blocked_until.isoformat() == "2030-01-02T00:00:00-08:00" or (
        fast.blocked_until.isoformat() == "2030-01-02T08:00:00+00:00"
    )
    world.say("again")
    assert len(world.cloud.requests) == 2

    clock.advance(timedelta(hours=20))
    world.cloud.refusal = None
    world.cloud.replies = [says("Back.")]
    assert last(world.say("now?")) == ("Back.", "cloud, gemini-fast")
    assert world.router.usage()[0].used == 1


def test_a_used_up_minute_is_short(world: World, clock: FakeClock) -> None:
    world.router.set_mode(Mode.CLOUD)
    world.cloud.refusal = (429, quota("PerMinute", 5, "30s"))
    world.say("hello")
    assert world.router.usage()[0].limit is None
    clock.advance(timedelta(seconds=32))
    assert world.router.usage()[0].blocked_until is None


def test_a_private_chat_never_reaches_the_cloud(world: World) -> None:
    world.router.set_mode(Mode.CLOUD)
    world.chat.set_private(True)
    assert last(world.say("I have a cold")) == ("Local.", "local, stand-in")
    world.local.models = []
    view = world.say("still a cold")
    assert view.lines[-1].who is Who.PROBLEM
    assert world.cloud.requests == []
    assert not view.can_ask_cloud

    world.chat.set_private(False)
    world.cloud.replies = [says("Hi.")]
    world.say("something else")
    assert "cold" not in world.cloud.heard()


def test_a_private_tool_makes_the_whole_exchange_private(world: World) -> None:
    world.local_says(call(("diary_read", {})), text("You have a cold."))
    view = world.say("how was yesterday")
    assert last(view) == ("You have a cold.", "local, stand-in")
    assert not view.can_ask_cloud
    # An answer without a model is private too.
    assert SECRET in world.say("read my diary").lines[-1].text
    # The local model saw both, so what it says now may repeat them.
    world.local_says(text("A cold, as I said."))
    world.say("sum it up")

    world.router.set_mode(Mode.CLOUD)
    world.cloud.replies = [calls(("diary_read", {})), says("I cannot.")]
    world.say("and what do you know")
    heard = world.cloud.heard()
    assert "cold" not in heard
    assert "yesterday" not in heard
    assert "private parts of P.A.G.E: diary" in heard
    assert "Could not use diary_read" in [line.text for line in world.chat.view().lines]


def test_private_guidance_keeps_everything_local(world: World) -> None:
    world.router.set_mode(Mode.CLOUD)
    world.guidance = Guidance("Listen.", strong=True, private=True)
    assert last(world.say("I feel low")) == ("Local.", "local, stand-in")
    assert world.cloud.requests == []


def test_private_is_passed_to_tools_that_keep_it(world: World) -> None:
    world.chat.set_private(True)
    world.local_says(call(("diary_note", {"text": "tea", "private": False})), text("Kept."))
    world.say("note tea")
    assert world.notes == [Note(text="tea", private=True)]
    # Asking for it in the cloud ends the cloud's part, and the local model goes on.
    world.chat.clear()
    world.chat.set_private(False)
    world.router.set_mode(Mode.CLOUD)
    world.cloud.replies = [calls(("diary_note", {"text": "coffee", "private": True}))]
    world.local_says(text("Kept to myself."))
    assert last(world.say("note coffee, privately")) == ("Kept to myself.", "local, stand-in")
    assert len(world.cloud.requests) == 1


def test_the_owner_can_ask_the_cloud_as_well(world: World) -> None:
    world.local_says(call(("diary_note", {"text": "tea"})), text("Meh."))
    view = world.say("a hard question")
    assert view.can_ask_cloud
    world.cloud.replies = [says("Better.")]
    world.chat.ask_cloud()
    view = world.chat.view()
    assert last(view) == ("Better.", "cloud, gemini-fast")
    assert view.lines[-1].reason == "you asked for the cloud"
    assert not view.can_ask_cloud
    with pytest.raises(PageError):
        world.chat.ask_cloud()


def test_the_owners_instructions_and_secrets_stay_here(world: World) -> None:
    folder = world.modules.settings.data_dir
    (folder / "instructions.md").write_text("I live in a lighthouse.", encoding="utf-8")
    world.router.set_mode(Mode.CLOUD)
    world.cloud.replies = [says("Fine.")]
    world.say("my password is hunter2, remember")
    assert "lighthouse" not in world.cloud.heard()
    assert "hunter2" not in world.cloud.heard()
    assert "my password is [removed]" in world.cloud.heard()


def test_background_work_leaves_half_of_the_quota(world: World, clock: FakeClock) -> None:
    cloud_only = Router(world.modules.database, clock, None, world.fast)
    model = cloud_only.background
    assert model is not None
    question = [Message(Role.OWNER, "write a plan")]
    world.cloud.refusal = (429, quota("PerDay", 4))
    for _ in range(2):
        # Refused by Google the first time, and by the router after that.
        with pytest.raises(PageError) as refused:
            model.ask(question, [], Stop(), lambda _: None)
        assert refused.value.code == "model_quota"
    world.cloud.refusal = None
    clock.advance(timedelta(days=1))
    world.cloud.replies = [says("Plan."), says("Plan.")]
    for _ in range(2):
        assert model.ask(question, [], Stop(), lambda _: None).origin == "cloud, gemini-fast"
    with pytest.raises(PageError) as caught:
        model.ask(question, [], Stop(), lambda _: None)
    assert caught.value.code == "model_quota"
    assert cloud_only.routes()[0].cloud


@pytest.mark.parametrize(
    ("chunks", "hint"),
    [
        ([{"promptFeedback": {"blockReason": "SAFETY"}}], "declined"),
        ([{"candidates": [{"finishReason": "SAFETY"}]}], "declined"),
        ([{"candidates": [{"finishReason": "MALFORMED_FUNCTION_CALL"}]}], "could not finish"),
        ([{"candidates": [{"content": {"parts": [{"text": "Half"}]}}]}], "in the middle"),
        ([{"candidates": 5}], "unexpected"),
    ],
)
def test_a_broken_cloud_answer_is_reported(
    world: World, chunks: list[dict[str, object]], hint: str
) -> None:
    world.router.set_mode(Mode.CLOUD)
    world.cloud.replies = [chunks, chunks]
    view = world.say("hello")
    assert view.lines[-1].who is Who.PROBLEM
    assert hint in view.lines[-1].text


def test_a_wrong_key_is_explained(world: World, clock: FakeClock) -> None:
    bad = GeminiProvider(world.cloud.url, "gemini-fast", "wrong")
    world.use(Router(world.modules.database, clock, None, bad))
    assert "did not accept the key" in world.say("hello").lines[-1].text


def test_no_model_at_all(world: World, clock: FakeClock) -> None:
    world.use(Router(world.modules.database, clock))
    assert "no model is set up" in world.say("hello").lines[-1].text
    assert world.router.background is None


def test_the_key_is_kept_in_a_private_file(tmp_path: Path, clock: FakeClock) -> None:
    folder = tmp_path / "data"
    settings = Settings(data_dir=folder)
    assert read_key(folder) is None
    assert not build_router(settings, clock).has_cloud
    with pytest.raises(PageError):
        save_key(folder, "short")
    save_key(folder, f" {KEY}\n")
    save_key(folder, KEY)
    assert read_key(folder) == KEY
    assert (folder / KEY_NAME).stat().st_mode & 0o777 == 0o600
    assert build_router(settings, clock).has_cloud
    assert not build_router(settings.model_copy(update={"cloud": False}), clock).has_cloud

    (folder / KEY_NAME).chmod(0o644)
    assert not build_router(settings, clock).has_cloud
    assert [check.ok for check in check_models(settings)] == [True, False]


def test_the_doctor_asks_ollama_for_the_model(tmp_path: Path) -> None:
    def check(url: str, model: str) -> tuple[bool, str]:
        settings = Settings(data_dir=tmp_path, ollama_url=url, ollama_model=model)
        found = check_models(settings)[0]
        return found.ok, found.detail

    local = FakeOllama(lambda _: text("hello"))
    with running(local):
        assert check(local.url, MODEL) == (True, f"{MODEL}, ready in Ollama")
        ok, detail = check(local.url, "other:4b")
        assert not ok
        assert "`ollama pull other:4b`" in detail
        local.models = [{"name": MODEL, "remote_host": "https://ollama.example"}]
        ok, detail = check(local.url, MODEL)
        assert not ok
        assert "runs in a cloud" in detail
        assert local.requests == []  # Asking does not start the model.
    ok, detail = check(local.url, MODEL)  # Ollama has stopped.
    assert not ok
    assert "cannot be reached" in detail
    assert local.url in detail
    assert check(local.url, "") == (True, "not set up")


def test_agents_leave_the_strong_model_alone_early(world: World, clock: FakeClock) -> None:
    # Its free limit is small, and unknown until Google refuses.
    router = Router(world.modules.database, clock, None, world.fast, world.strong)
    model = router.background
    assert model is not None
    world.cloud.replies = [says("Plan.") for _ in range(ASSUMED_STRONG_LIMIT // 2 + 1)]
    question = [Message(Role.OWNER, "write a plan")]
    used = [model.ask(question, [], Stop(), lambda _: None).origin for _ in range(11)]
    assert used == ["cloud, gemini-strong"] * 10 + ["cloud, gemini-fast"]
