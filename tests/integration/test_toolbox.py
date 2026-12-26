"""Which tools a small local model gets, with all modules of P.A.G.E on."""

import json
import re
from collections.abc import Generator
from datetime import time
from pathlib import Path

import pytest
from fake_ollama import MODEL, FakeOllama, Reply, Request, call, running, text
from fakes import FakeClock

from page.adapters.models.ollama import CONTEXT_TOKENS, OllamaProvider
from page.app import MODULES
from page.core.chat import LOCAL_ROOM, LOCAL_TOOLS, MAX_MESSAGE, Chat, ChatView
from page.core.config import Settings
from page.core.instant import InstantRoute
from page.core.modules import Modules
from page.core.registry import Guidance
from page.core.router import Router
from page.core.runner import ToolRunner
from page.core.toolbox import OPEN_TOOLS, Toolbox, shortened
from page.modules.calendar.models import ChangeEvent

CHARACTERS_PER_TOKEN = 3
"""Fewer than measured with a real model (3.5), to be careful."""


class Everything:
    """A chat with every module, and a stand-in for the local model."""

    def __init__(self, folder: Path, clock: FakeClock, fake: FakeOllama) -> None:
        self.fake = fake
        settings = Settings(data_dir=folder, timezone="America/New_York")
        self.modules = Modules(settings, clock, MODULES)
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        instant = InstantRoute(self.modules, self.runner)
        router = Router(self.modules.database, clock, OllamaProvider(fake.url, MODEL))
        self.chat = Chat(self.modules, self.runner, instant, router, start=lambda work: work())
        self._count = 0

    def say(self, message: str, *replies: Reply) -> ChatView:
        waiting = list(replies)

        def answer(request: Request) -> Reply:
            del request
            return waiting.pop(0)

        self.fake.brain = answer
        self._count += 1
        self.chat.send(message, str(self._count))
        assert not waiting
        return self.chat.view()

    def offered(self, request: int = -1) -> list[str]:
        return [tool["function"]["name"] for tool in self.fake.requests[request]["tools"]]


def _murmur(request: Request) -> Reply:
    del request
    return text("Hm.")


@pytest.fixture
def page(tmp_path: Path, clock: FakeClock) -> Generator[Everything]:
    with running(FakeOllama(_murmur)) as fake:
        yield Everything(tmp_path, clock, fake)


@pytest.mark.parametrize(
    ("question", "tool"),
    [
        ("could you remind me to call Ada in twenty minutes or so", "reminders_add"),
        ("am I free on Friday afternoon?", "calendar_free"),
        ("find two hours for the gym this week", "calendar_fit"),
        ("dinner with Ada on Friday at seven", "calendar_add"),
        ("move the dentist to Friday", "calendar_change"),
        ("cancel the training tomorrow", "calendar_delete"),
        ("push the team meeting back by an hour", "calendar_change"),
        ("make lunch with Ada longer", "calendar_change"),
        ("rename the haircut", "calendar_change"),
        ("will I need an umbrella?", "world_weather"),
        ("have someone research how tea shops make money", "projects_delegate"),
        ("where is that thought about a floating tea house", "ideas_find"),
        ("help me think through a name for the shop", "brainstorm_start"),
        ("I feel a bit lost in life", "advisor_start"),
        ("stop interrupting me for an hour", "initiative_quiet"),
        ("open the music app", "actions_run"),
        ("is the laptop getting too hot?", "machine_status"),
        ("what does the error on my screen mean", "laptop_look"),
        ("did the bank send me an email about the loan", "mail_list"),
        ("write back that I will come on Friday, as an answer to the mail", "mail_draft"),
        ("let a team of agents prepare the opening of my tea shop", "projects_pursue"),
        ("make me a routine for the evening", "protocols_save"),
        ("half an hour of concentrated work, go", "focus_start"),
        ("could you hop into the voice call", "discord_join"),
        ("what facts do you remember about my travels", "memory_index"),
        ("run my good morning routine by yourself on weekdays at 7", "schedules_add"),
        ("whenever a job is finished, make a backup", "schedules_add_trigger"),
        ("anything at all", "memory_save"),
        ("water the plants on the balcony", "repair_missing"),
        ("is there anything broken in you?", "repair_list"),
        ("what did I decide about pricing?", "files_search"),
        ("read me the rest of that document", "files_read"),
    ],
)
def test_the_right_tool_is_at_hand(page: Everything, question: str, tool: str) -> None:
    page.say(question, text("Hm."))
    assert tool in page.offered()
    assert OPEN_TOOLS in page.offered()


def test_the_longest_question_fits_into_the_window(page: Everything) -> None:
    for number in range(6):
        page.say(f"{number} " + "remind project calendar " * 100, text("word " * 600))
    page.say(("remind project agent calendar idea " * 200)[:MAX_MESSAGE], text("Hm."))
    request = page.fake.requests[-1]
    tools = json.dumps([tool["function"] for tool in request["tools"]])
    assert len(tools) < LOCAL_TOOLS * 1.15
    size = len(json.dumps(request["messages"])) + len(tools)
    assert size < LOCAL_ROOM * 1.05
    # Some room is left for the answer.
    assert size / CHARACTERS_PER_TOKEN < CONTEXT_TOKENS - 700


def test_long_tool_results_make_room_for_the_question(page: Everything) -> None:
    page.runner.run("projects_create", {"name": "Tea", "goal": "Sell tea."})
    for name in "abcdef":
        page.runner.run(
            "projects_save_file", {"project": "Tea", "file": f"{name}.md", "text": name * 5000}
        )
    reads = [("projects_read_file", {"project": "Tea", "file": f"{name}.md"}) for name in "abcdef"]
    page.say("look through the files of the tea project", call(*reads), text("They are long."))
    messages = page.fake.requests[-1]["messages"]
    assert messages[1]["content"].startswith("look through")
    assert "left out to save room" in messages[3]["content"]
    assert len(messages[-1]["content"]) > 1500
    assert sum(len(message["content"]) for message in messages) < LOCAL_ROOM


def test_a_model_can_open_another_part(page: Everything) -> None:
    view = page.say(
        "hm, that other thing",
        call((OPEN_TOOLS, {"part": "projects"})),
        call(("projects_list", {})),
        text("There are no projects."),
    )
    assert "projects_delegate" not in page.offered(0)
    assert "projects_delegate" in page.offered(1)
    assert "- projects: " in page.fake.requests[0]["messages"][0]["content"]
    # Looking for a tool is not worth a line for the owner.
    assert [line.text for line in view.lines[1:]] == [
        "Used projects_list",
        "There are no projects.",
    ]


def test_an_unknown_part_is_explained(page: Everything) -> None:
    page.say("hm", call((OPEN_TOOLS, {"part": "garage"})), text("I cannot."))
    assert "no part called garage" in page.fake.requests[-1]["messages"][-1]["content"]


def test_a_follow_up_keeps_the_tools(page: Everything) -> None:
    add = call(("reminders_add", {"text": "call Ada", "in_minutes": 20}))
    page.say("could you remind me to call Ada in twenty minutes", add, text("I will."))
    page.say("actually, make it an hour", text("Hm."))
    assert "reminders_move" in page.offered()


def test_the_model_sees_only_local_times(page: Everything) -> None:
    page.say("how late is it", text("Seven."))
    instructions = page.fake.requests[-1]["messages"][0]["content"]
    assert "It is now Tuesday 2030-01-01 07:00 for the owner." in instructions
    assert "UTC" not in instructions


def test_a_promise_without_a_tool_gets_a_second_try(page: Everything) -> None:
    fact = {"topic": "travel", "text": "Prefers trains.", "when_to_look": "planning a trip"}
    view = page.say(
        "I prefer trains to planes",
        text("Noted. I'll keep that in mind."),
        call(("memory_save", fact)),
        text("Saved."),
    )
    assert "you called no tool" in page.fake.requests[1]["messages"][-1]["content"]
    # The reminder is gone once the tool ran, and it never becomes part of the conversation.
    assert page.fake.requests[2]["messages"][-1]["role"] == "tool"
    assert [line.text for line in view.lines[1:]] == ["Used memory_save", "Saved."]


def test_a_promise_to_move_something_gets_a_second_try(page: Everything) -> None:
    page.say(
        "move the dentist to Friday",
        text("I will move it to Friday. Please confirm."),
        call(("calendar_change", {"event": "dentist", "new_day": "2030-01-04"})),
        text("No calendar is connected."),
    )
    check = page.fake.requests[1]["messages"][-1]["content"]
    assert "you called no tool" in check
    assert "calendar_change" in check


def test_a_model_can_write_a_time_that_the_calendar_takes(page: Everything) -> None:
    # Ollama follows the schema to the letter. "format": "time" would demand seconds and a zone.
    tools = {tool.name: tool for tool in Toolbox(page.modules).everything().tools}
    assert all('"format": "time"' not in json.dumps(tool.parameters) for tool in tools.values())
    properties = tools["calendar_change"].parameters["properties"]
    assert isinstance(properties, dict)
    pattern = str(properties["new_time"]["pattern"])  # pyright: ignore[reportUnknownArgumentType]
    for moment, fits in (("17:30", True), ("00:00", True), ("24:00", False), ("17:30:00Z", False)):
        assert bool(re.search(pattern, moment)) == fits
    assert ChangeEvent.model_validate({"event": "tea", "new_time": "17:30"}).new_time == time(
        17, 30
    )


def test_an_order_is_not_answered_with_a_question(page: Everything) -> None:
    asks = text("Which dentist do you mean?")
    change = call(("calendar_change", {"event": "dentist", "new_day": "friday"}))
    page.say("could you move the dentist to Friday", asks, change, text("None is connected."))
    check = page.fake.requests[1]["messages"][-1]["content"]
    assert "Do not ask back" in check
    assert "what the owner said: calendar_change." in check
    # After it tried, its question has a reason.
    view = page.say("move the dentist to Friday", change, text("Shall I add one?"))
    assert view.lines[-1].text == "Shall I add one?"
    # The model may insist, and the owner then sees its question.
    view = page.say("move the dentist to Friday", asks, asks)
    assert view.lines[-1].text == "Which dentist do you mean?"


@pytest.mark.parametrize(
    "message", ["I had a long day", "tell me about tea", "am I free on Friday?", "how are you"]
)
def test_a_talk_may_have_questions(page: Everything, message: str) -> None:
    assert page.say(message, text("Hm. And you?")).lines[-1].text == "Hm. And you?"


def test_a_repeated_promise_is_marked(page: Everything) -> None:
    promise = text("I've set a reminder for you.")
    view = page.say("the usual, please", promise, promise)
    assert view.lines[-1].text.endswith("(Nothing was saved or changed just now: no tool ran.)")
    view = page.say("how are you", text("I will be brief: well."))
    assert view.lines[-1].text == "I will be brief: well."


def test_a_module_that_leads_the_conversation_keeps_its_tools(tmp_path: Path) -> None:
    modules = Modules(Settings(data_dir=tmp_path), FakeClock(), MODULES)
    modules.migrate()
    ToolRunner(modules).run("brainstorm_start", {"topic": "a tea shop"})
    [guidance] = modules.guidance()
    assert isinstance(guidance, Guidance)
    assert guidance.module == "brainstorm"
    offer = Toolbox(modules).fitting("blue", "", {guidance.module}, [], LOCAL_TOOLS)
    assert "brainstorm_note" in {tool.name for tool in offer.tools}


def test_schemas_keep_what_a_model_needs() -> None:
    schema: dict[str, object] = {
        "$defs": {"Name": {"type": "string", "pattern": "x", "minLength": 2}},
        "title": "Input",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "title": {"$ref": "#/$defs/Name", "description": "A title."},
            "size": {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": None},
            "names": {"type": "array", "items": {"$ref": "#/$defs/Name"}},
            "one": {"anyOf": [{"type": "integer"}, {"$ref": "#/$defs/Name"}]},
        },
        "required": ["title"],
    }
    assert shortened(schema) == {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A title."},
            "size": {"type": "integer"},
            "names": {"type": "array", "items": {"type": "string"}},
            "one": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
        },
        "required": ["title"],
    }


def test_a_request_that_does_not_fit_is_explained(page: Everything) -> None:
    page.fake.status = 400
    refusal = [{"error": "request (9000 tokens) exceeds the available context size (8192 tokens)"}]
    assert "too long for the local model" in page.say("hello", refusal).lines[-1].text


def test_a_refusal_is_noted_even_if_the_model_forgets(page: Everything) -> None:
    page.say("order me a pizza", text("I cannot place orders on your behalf."))
    page.say("what is the capital of Australia", text("Canberra."))
    looks = call(("reminders_list", {}))
    page.say("did I plan anything", looks, text("I don't have any reminders for you."))
    issues = page.runner.run("repair_list", {}).model_dump()["issues"]
    assert [(issue["title"], issue["own_words"]) for issue in issues] == [
        ("order me a pizza", True)
    ]


def test_what_the_model_notes_itself_is_not_noted_twice(page: Everything) -> None:
    notes = call(("repair_missing", {"wish": "Order food"}))
    page.say("order me a pizza", notes, text("I cannot do that yet, but I noted it."))
    issues = page.runner.run("repair_list", {}).model_dump()["issues"]
    assert [issue["title"] for issue in issues] == ["Order food"]


def test_an_unwanted_offer_is_cut_off_without_asking_again(page: Everything) -> None:
    view = page.say(
        "is the laptop getting too hot?",
        text("It is fine, at 45 \u00b0C.\n\nIf you\u2019d like, I can keep an eye on it."),
    )
    assert view.lines[-1].text == "It is fine, at 45 \u00b0C."
    # What the model sees of its own answers is what the owner saw.
    page.say("and now?", text("Still fine."))
    assert "keep an eye" not in str(page.fake.requests[-1]["messages"])


def test_a_request_needs_no_second_yes(page: Everything) -> None:
    view = page.say(
        "remind me to call Ada in about twenty minutes",
        text("Certainly. Shall I set a reminder to call Ada in 20 minutes?"),
        call(("reminders_add", {"text": "call Ada", "in_minutes": 20})),
        text("You will be reminded at 07:20. Would you like me to add anything else?"),
    )
    assert "Do not ask back" in page.fake.requests[1]["messages"][-1]["content"]
    assert [line.text for line in view.lines[1:]] == [
        "Used reminders_add",
        "You will be reminded at 07:20.",
    ]


def test_a_model_that_insists_on_asking_may_ask(page: Everything) -> None:
    question = text("Shall I set it for 7:20?")
    view = page.say("remind me to call Ada soon", question, question)
    # An offer is not a claim, so there is no line that nothing was saved.
    assert view.lines[-1].text == "Shall I set it for 7:20?"


def test_a_thinking_partner_may_ask_and_offer(page: Everything) -> None:
    page.runner.run("brainstorm_start", {"topic": "A name for the shop"})
    answer = "Leaf is short. Would you like me to turn it around?"
    view = page.say("what about Leaf as a name", text(answer))
    assert view.lines[-1].text == answer
    assert "Keep it short." not in page.fake.requests[-1]["messages"][0]["content"]
