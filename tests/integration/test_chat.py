"""The chat with the real focus module and a stand-in for Ollama."""

import json
import time
from collections.abc import Callable, Generator
from dataclasses import replace
from pathlib import Path

import pytest
from fake_ollama import MODEL, FakeOllama, Reply, Request, call, running, text
from fakes import FakeClock

from page.adapters.models import ollama
from page.adapters.models.ollama import OllamaProvider
from page.core import chat as chat_module
from page.core.chat import INSTRUCTIONS_NAME, MAX_ROUNDS, Chat, ChatView, Who, in_background
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.provider import Message, Role, Stop
from page.core.router import Router
from page.core.runner import ToolRunner


class Script:
    """Answers with the given replies, one after the other."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)

    def __call__(self, request: Request) -> Reply:
        del request
        return self.replies.pop(0)


class Talk:
    def __init__(self, folder: Path, clock: FakeClock, fake: FakeOllama) -> None:
        self.fake = fake
        self.modules = Modules(Settings(data_dir=folder), clock, [installed("focus")])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.chat = self.new(lambda work: work())
        self._count = 0

    def new(self, start: chat_module.Start) -> Chat:
        instant = InstantRoute(self.modules, self.runner)
        local = OllamaProvider(self.fake.url, MODEL)
        router = Router(self.modules.database, self.modules.clock, local)
        return Chat(self.modules, self.runner, instant, router, start)

    def say(self, message: str, *replies: Reply) -> ChatView:
        self.fake.brain = Script(*replies)
        self._count += 1
        self.chat.send(message, str(self._count))
        return self.chat.view()

    def sessions(self) -> list[dict[str, object]]:
        return json.loads(self.runner.run("focus_today", {}).model_dump_json())["sessions"]

    def heard(self) -> list[dict[str, object]]:
        """The messages in the last request, without the instructions."""
        return self.fake.requests[-1]["messages"][1:]


@pytest.fixture
def talk(tmp_path: Path, clock: FakeClock) -> Generator[Talk]:
    with running(FakeOllama(Script())) as fake:
        yield Talk(tmp_path, clock, fake)


def test_a_listed_sentence_never_reaches_the_model(talk: Talk) -> None:
    view = talk.say("focus on tea for 5 minutes")
    assert view.lines[-1].text == "Focusing on tea for 5 minutes."
    assert view.lines[-1].route == "instant"
    assert talk.fake.requests == []


def test_a_slow_tool_does_not_hold_up_the_chat(talk: Talk) -> None:
    tools = talk.modules.active[0].tools
    tools["focus_start"] = replace(tools["focus_start"], slow=True)
    waiting: list[Callable[[], None]] = []
    chat = talk.new(waiting.append)
    chat.send("focus on tea for 5 minutes", "1")
    assert chat.view().busy
    assert talk.sessions() == []
    waiting.pop()()
    assert chat.view().lines[-1].text == "Focusing on tea for 5 minutes."
    assert not chat.view().busy
    assert talk.fake.requests == []


def test_a_loose_sentence_works_through_the_model(talk: Talk) -> None:
    view = talk.say(
        "let's do a quick one on tea",
        call(("focus_start", {"task": "tea", "minutes": 25})),
        text("Started ", "25 minutes."),
    )
    assert [(line.who, line.text) for line in view.lines[1:]] == [
        (Who.TOOL, "Used focus_start"),
        (Who.PAGE, "Started 25 minutes."),
    ]
    assert view.lines[-1].route == "local, stand-in"
    assert (view.busy, view.partial) == (False, "")
    assert [session["task"] for session in talk.sessions()] == ["tea"]
    assert [message["role"] for message in talk.heard()] == ["user", "assistant", "tool"]
    assert '"status":"running"' in str(talk.heard()[-1]["content"])


def test_reasoning_is_neither_shown_nor_sent_back(talk: Talk) -> None:
    # Some models think although they are asked not to, and Ollama leaves out the opening tag.
    reasoning = ("The owner greets me. ", "Be brief.\n</th", "ink>\n\n")
    view = talk.say("how are you", text(*reasoning, "Fully ", "operational."))
    assert view.lines[-1].text == "Fully operational."
    talk.say("and now", text(*reasoning), text("unused"))
    assert "gave no answer" in talk.chat.view().lines[-1].text

    talk.say(
        "is a timer running at the moment",
        [*text(*reasoning)[:-1], *call(("focus_status", {}))],
        text("<think>\nIt runs.</think>It runs."),
    )
    assert talk.chat.view().lines[-1].text == "It runs."
    assert "greets me" not in str(talk.fake.requests)
    assert "think>" not in str(talk.fake.requests)


def test_reasoning_never_shows_up_while_the_model_writes(talk: Talk) -> None:
    provider = OllamaProvider(talk.fake.url, MODEL)

    def shown(*pieces: str) -> list[str]:
        talk.fake.brain = Script(text(*pieces))
        seen: list[str] = []
        question = [Message(Role.OWNER, "hello")]
        answer = provider.ask(question, [], Stop(), seen.append)
        assert "".join(seen) == answer.text
        return seen

    assert shown("Hmm.", "</think>", "\n\nGood ", "day.") == ["Good ", "day."]
    assert shown("Good ", "day.") == ["Good day."]  # It could still have been reasoning.
    assert shown("Good ", "day.") == ["Good ", "day."]


def test_the_model_sees_only_the_tools_that_are_on(talk: Talk) -> None:
    talk.say("hello", text("Hi."))
    tools = {tool["function"]["name"]: tool["function"] for tool in talk.fake.requests[-1]["tools"]}
    assert "focus_start" in tools
    assert "request_key" not in tools["focus_start"]["parameters"]["properties"]
    talk.modules.switch("focus", on=False)
    talk.say("hello again", text("Hi."))
    assert talk.fake.requests[-1]["tools"] == []


def test_the_model_remembers_what_was_said(talk: Talk) -> None:
    talk.say("focus on tea for 5 minutes")
    talk.say("and now something else", text("Sure."))
    contents = [message["content"] for message in talk.heard()]
    assert contents == [
        "focus on tea for 5 minutes",
        "Focusing on tea for 5 minutes.",
        "and now something else",
    ]
    talk.chat.clear()
    assert talk.chat.view().lines == []
    talk.say("who am I", text("You."))
    assert len(talk.heard()) == 1


def test_old_messages_are_left_out_from_a_question_on(
    talk: Talk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat_module, "MAX_HISTORY", 100)
    for number in range(5):
        talk.say(f"{number} " + "x" * 30, text("y" * 30))
    heard = talk.heard()
    assert heard[0]["role"] == "user"
    assert str(heard[-1]["content"]).startswith("4 ")
    assert len(heard) == 3
    talk.say("z" * 500, text("Long."))
    assert len(talk.heard()) == 1


def test_a_delete_waits_for_approval_and_then_goes_on(talk: Talk) -> None:
    talk.say("focus on tea for 5 minutes")
    session = talk.sessions()[0]["id"]
    view = talk.say(
        "get rid of it",
        call(("focus_delete", {"session_id": session}), ("focus_today", {})),
        text("Gone."),
    )
    assert view.approval is not None
    assert "“tea”" in view.approval.effect
    assert not view.busy
    assert len(talk.sessions()) == 1
    with pytest.raises(PageError):
        talk.chat.decide("another", approved=True)

    talk.chat.decide(view.approval.id, approved=True)
    view = talk.chat.view()
    assert view.lines[-1].text == "Gone."
    assert view.approval is None
    assert talk.sessions() == []
    with pytest.raises(PageError):
        talk.chat.decide("again", approved=True)


def test_a_refused_delete_does_nothing(talk: Talk) -> None:
    talk.say("focus on tea for 5 minutes")
    delete = call(("focus_delete", {"session_id": talk.sessions()[0]["id"]}))
    view = talk.say("get rid of it", delete, text("Then not."))
    assert view.approval is not None
    talk.chat.decide(view.approval.id, approved=False)
    assert "refused" in str(talk.heard()[-1]["content"])
    assert len(talk.sessions()) == 1


def test_writing_something_else_is_not_an_approval(talk: Talk) -> None:
    talk.say("focus on tea for 5 minutes")
    delete = call(("focus_delete", {"session_id": talk.sessions()[0]["id"]}), ("focus_today", {}))
    talk.say("get rid of it", delete)
    view = talk.say("yes, do it", text("What?"))
    assert view.approval is None
    assert len(talk.sessions()) == 1
    # Every call has a result, in order.
    assert [message.get("tool_name") for message in talk.heard()[-3:]] == [
        "focus_delete",
        "focus_today",
        None,
    ]


def test_the_same_call_twice_in_one_answer_starts_once(talk: Talk) -> None:
    start = ("focus_start", {"task": "tea", "request_key": "made up"})
    view = talk.say("go for tea", call(start, start), text("Going."))
    assert view.lines[-1].text == "Going."
    assert len(talk.sessions()) == 1


def test_an_interruption_is_answered_together_but_nothing_is_done_twice(talk: Talk) -> None:
    start = call(("focus_start", {"task": "tea"}))
    talk.say("go for tea", start, text("Going for tea, as you wish."))
    assert "interrupted" not in str(talk.fake.requests)

    talk.fake.brain = Script(start, text("It runs already."))
    talk.chat.send("and nothing else please", "next", interrupts=True)
    assert "interrupted your answer" in str(talk.fake.requests[-1]["messages"][0])
    assert [message["content"] for message in talk.heard() if message["role"] == "user"] == [
        "go for tea",
        "and nothing else please",
    ]
    assert len(talk.sessions()) == 1

    talk.say("and now", text("Quiet."))
    assert "interrupted your answer" not in str(talk.fake.requests[-1]["messages"][0])


def test_an_interruption_is_no_approval(talk: Talk) -> None:
    talk.say("focus on tea for 5 minutes")
    talk.say("get rid of it", call(("focus_delete", {"session_id": talk.sessions()[0]["id"]})))
    talk.fake.brain = Script(text("Use the button."))
    talk.chat.send("yes yes do it", "over", interrupts=True)
    assert talk.chat.view().approval is None
    assert len(talk.sessions()) == 1


def test_a_message_sent_twice_is_taken_once(talk: Talk) -> None:
    talk.fake.brain = Script(text("Hi."))
    for _ in range(2):
        talk.chat.send("hello", "same")
    assert len(talk.chat.view().lines) == 2


def test_one_mistake_is_explained_to_the_model_and_two_end_it(talk: Talk) -> None:
    wrong = call(("focus_start", {"minutes": 999}))
    view = talk.say("go", wrong, text("Too long, sorry."))
    assert view.lines[-1].text == "Too long, sorry."
    assert "180" in str(talk.heard()[-1]["content"])

    view = talk.say("go on", wrong, call(("format_disk", {})))
    assert view.lines[-1].who is Who.PROBLEM
    assert "could not work out" in view.lines[-1].text
    assert talk.sessions() == []


def test_a_model_that_goes_in_circles_is_stopped(talk: Talk) -> None:
    view = talk.say("go", *[call(("focus_today", {}))] * (MAX_ROUNDS + 1))
    assert view.lines[-1].who is Who.PROBLEM
    assert len(talk.fake.requests) == MAX_ROUNDS
    view = talk.say("go", call(*[("focus_today", dict[str, object]())] * 20))
    assert "too many" in view.lines[-1].text


def test_the_owners_instructions_are_added(talk: Talk) -> None:
    folder = talk.modules.settings.data_dir
    (folder / INSTRUCTIONS_NAME).write_text("Always mention tea.", encoding="utf-8")
    talk.say("hello", text("Tea."))
    instructions = talk.fake.requests[-1]["messages"][0]
    assert instructions["role"] == "system"
    assert "Always mention tea." in instructions["content"]
    assert "Tuesday 2030-01-01" in instructions["content"]


def test_the_model_is_told_how_to_address_the_owner(talk: Talk) -> None:
    talk.say("hello", text("Hello."))
    assert "address the owner as" not in talk.fake.requests[-1]["messages"][0]["content"]
    talk.modules.settings = talk.modules.settings.model_copy(update={"address": "boss"})
    talk.say("hello", text("Hello, boss."))
    assert 'address the owner as "boss"' in talk.fake.requests[-1]["messages"][0]["content"]


@pytest.mark.parametrize(
    ("chunks", "hint"),
    [
        ([{"error": "private text"}], "could not finish"),
        ([{"message": {"content": "Half an"}}], "in the middle"),
        ([{"message": 5}], "unexpected"),
        ([{"done": True}], "no answer"),
    ],
)
def test_a_broken_answer_is_reported(talk: Talk, chunks: Reply, hint: str) -> None:
    view = talk.say("hello", chunks)
    assert view.lines[-1].who is Who.PROBLEM
    assert hint in view.lines[-1].text
    assert "private text" not in view.lines[-1].text
    assert not view.busy
    assert talk.say("hello", text("Hi.")).lines[-1].text == "Hi."


def test_a_model_in_ollamas_cloud_gets_nothing(talk: Talk) -> None:
    talk.fake.models = [{"name": MODEL, "remote_host": "https://cloud.example"}]
    assert "cloud" in talk.say("a private thing").lines[-1].text
    talk.fake.models = []
    assert "does not have" in talk.say("a private thing").lines[-1].text
    assert talk.fake.requests == []


def test_without_ollama_the_typed_commands_still_work(tmp_path: Path, clock: FakeClock) -> None:
    fake = FakeOllama(Script())
    with running(fake):
        talk = Talk(tmp_path, clock, fake)
    assert "cannot be reached" in talk.say("hello").lines[-1].text
    assert talk.say("focus on tea").lines[-1].text == "Focusing on tea for 50 minutes."


def test_a_silent_model_is_given_up(talk: Talk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ollama, "SILENCE_SECONDS", 0.05)
    talk.fake.pause = 0.3
    assert "too long" in talk.say("hello", text("Hi.")).lines[-1].text


def test_stopping_while_the_model_is_silent(talk: Talk) -> None:
    talk.fake.pause = 0.5
    talk.fake.brain = Script(text("Too late."), text("Hi."))
    talk.chat = talk.new(in_background)
    talk.chat.send("hello", "1")
    while not talk.fake.requests:
        time.sleep(0.01)
    assert talk.chat.view().busy
    with pytest.raises(PageError) as caught:
        talk.chat.send("hello?", "2")
    assert caught.value.code == "chat_busy"

    talk.chat.stop()
    assert not talk.chat.view().busy
    talk.fake.pause = 0
    talk.chat.send("hello again", "3")
    while talk.chat.view().busy:
        time.sleep(0.01)
    assert [line.text for line in talk.chat.view().lines] == [
        "hello",
        "Stopped.",
        "hello again",
        "Hi.",
    ]
