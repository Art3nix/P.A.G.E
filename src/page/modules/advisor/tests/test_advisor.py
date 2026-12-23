"""The advisor, and the promise that nothing said to it reaches a cloud model."""

from datetime import timedelta
from pathlib import Path

import pytest
from fakes import FakeClock, FakeModel

from page.core.chat import Chat, Who
from page.core.config import Settings
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.provider import Message, Role, ToolCall
from page.core.router import Mode, Router
from page.core.runner import ToolRunner


def says(text: str) -> Message:
    return Message(Role.MODEL, text)


def calls(tool: str, **arguments: object) -> Message:
    return Message(Role.MODEL, "", (ToolCall(tool, arguments),))


class Advisor:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.local = FakeModel("local")
        self.cloud = FakeModel("cloud")
        self.modules = Modules(Settings(data_dir=folder), clock, [installed("advisor")])
        self.modules.migrate()
        self.router = Router(self.modules.database, clock, self.local, self.cloud)
        runner = ToolRunner(self.modules)
        instant = InstantRoute(self.modules, runner)
        self.chat = Chat(self.modules, runner, instant, self.router, start=lambda work: work())
        self._count = 0

    def say(self, message: str) -> str:
        self._count += 1
        self.chat.send(message, str(self._count))
        return self.chat.view().lines[-1].text


@pytest.fixture
def advisor(tmp_path: Path, clock: FakeClock) -> Advisor:
    return Advisor(tmp_path, clock)


def test_a_talk_stays_local_whatever_is_chosen(advisor: Advisor) -> None:
    advisor.router.set_mode(Mode.CLOUD)
    assert advisor.say("I need some advice").startswith("I am listening.")
    assert advisor.say("I feel lost") == "I see."
    assert "life advisor" in advisor.local.heard[0].text
    advisor.local.broken = True
    advisor.say("Are you there?")
    assert advisor.chat.view().lines[-1].who is Who.PROBLEM
    assert advisor.cloud.heard == []

    advisor.say("end the talk with my advisor")
    advisor.say("hello")
    assert [message.text for message in advisor.cloud.heard[1:]] == ["hello"]
    assert advisor.cloud.offered == set()


def test_it_remembers_only_what_was_approved(advisor: Advisor) -> None:
    advisor.say("I need some advice")
    wanted = calls("advisor_remember", kind="goal", text="Learn to sail.")
    advisor.local.replies = [wanted, says("Then not."), wanted, says("I will.")]
    for approved in (False, True):
        advisor.say("I want to learn to sail")
        approval = advisor.chat.view().approval
        assert approval is not None
        assert approval.effect == "Let the advisor remember this goal: “Learn to sail.”."
        assert advisor.modules.guidance()[0].text.count("Learn to sail") == 0
        advisor.chat.decide(approval.id, approved=approved)
    assert advisor.say("what does my advisor know about me") == "1. goal: Learn to sail."
    assert "- goal: Learn to sail." in advisor.modules.guidance()[0].text


def test_a_forgotten_talk_ends_by_itself(advisor: Advisor, clock: FakeClock) -> None:
    advisor.say("I need some advice")
    clock.advance(timedelta(hours=2))
    assert advisor.modules.guidance()[0].private
    clock.advance(timedelta(hours=2))
    assert advisor.modules.guidance()[0].private
    clock.advance(timedelta(hours=4))
    assert advisor.modules.guidance() == []


def test_forgetting(advisor: Advisor) -> None:
    runner = ToolRunner(advisor.modules)
    for _ in range(2):
        fact = {"kind": "fact", "text": "Likes tea.", "request_key": "a"}
        runner.run("advisor_remember", fact, approved=True)
    advisor.local.replies = [calls("advisor_forget", memory_id=1), says("Gone.")]
    advisor.say("forget the tea")
    approval = advisor.chat.view().approval
    assert approval is not None
    assert "“Likes tea.”" in approval.effect
    advisor.chat.decide(approval.id, approved=True)
    assert advisor.say("what does my advisor know about me").startswith("Nothing yet.")
