"""The memory module on a real database, with invented facts."""

from argparse import ArgumentParser
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeClock, FakeModel

from page.core.chat import Chat
from page.core.config import Settings
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.modules import Modules, installed
from page.core.provider import Message, Role, ToolCall
from page.core.router import Router
from page.core.runner import ApprovalRequiredError, ToolRunner
from page.core.transcript import StoredTranscript
from page.modules.memory.models import FactList, TopicList


class Desk:
    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.modules = Modules(Settings(data_dir=folder), clock, [installed("memory")])
        self.modules.migrate()
        self.runner = ToolRunner(self.modules)
        self.instant = InstantRoute(self.modules, self.runner)
        self.local, self.cloud = FakeModel("local"), FakeModel("cloud")

    def run(self, action: str, *, approved: bool = False, **arguments: Any) -> Any:
        return self.runner.run(f"memory_{action}", arguments, approved=approved)

    def save(self, topic: str, text: str, look: str = "about it", **more: Any) -> Any:
        return self.run("save", topic=topic, text=text, when_to_look=look, **more)

    def recall(self, question: str, *, private: bool = False) -> str:
        return "\n".join(self.modules.recall(question, private=private))

    def ask(self, text: str, *, cloud: bool = False, private: bool = False) -> str:
        """The instructions that the model got."""
        model = self.cloud if cloud else self.local
        router = Router(
            self.modules.database,
            self.modules.clock,
            None if cloud else self.local,
            self.cloud if cloud else None,
        )
        chat = Chat(self.modules, self.runner, self.instant, router, start=lambda work: work())
        chat.set_private(private)
        chat.send(text, text)
        return [item.text for item in model.heard if item.role.value == "system"][-1]


@pytest.fixture
def desk(tmp_path: Path, clock: FakeClock) -> Desk:
    return Desk(tmp_path, clock)


def test_the_index_comes_with_every_question_and_facts_only_when_they_fit(desk: Desk) -> None:
    desk.save("food", "Likes waffles without gluten.", "meals, cooking, restaurants")
    desk.save("travel", "Prefers trains to planes.", "trips and tickets")
    heard = desk.ask("How do I sort a list?")
    assert "- food: meals, cooking, restaurants" in heard
    assert "waffles" not in heard
    assert "trains" not in heard
    heard = desk.ask("Is a waffle a good breakfast?")
    assert "Likes waffles" in heard
    assert "Prefers trains" not in heard


def test_reading_and_searching_a_topic(desk: Desk) -> None:
    desk.save("Food", "Likes waffles.")
    desk.save("food", "Dislikes olives.", look="")
    found = desk.run("read", topic="food")
    assert isinstance(found, FactList)
    assert [fact.text for fact in found.facts] == ["Likes waffles.", "Dislikes olives."]
    assert [fact.text for fact in desk.run("find", words="olive").facts] == ["Dislikes olives."]
    with pytest.raises(PageError, match="no topic"):
        desk.run("read", topic="music")


def test_a_new_topic_gets_a_line_in_the_index_even_if_the_model_forgets_it(desk: Desk) -> None:
    desk.save("food", "Likes waffles.", look="")
    assert desk.run("index").topics[0].description == "anything about food"


@pytest.mark.parametrize("text", ["My salary is low.", "Takes medication.", "The sister is Ada."])
def test_personal_things_need_approval(desk: Desk, text: str) -> None:
    with pytest.raises(PageError, match="approve"):
        desk.save("life", text)
    with pytest.raises(ApprovalRequiredError, match="Remember this"):
        desk.run("save_personal", topic="life", text=text, when_to_look="x")


def test_nothing_from_a_private_chat_is_saved_without_approval(desk: Desk) -> None:
    with pytest.raises(PageError, match="approve"):
        desk.save("food", "Likes waffles.", private=True)


def test_private_facts_never_reach_a_cloud_model(desk: Desk) -> None:
    desk.save("food", "Likes waffles.")
    secret = {"topic": "health", "text": "Had a cold in May.", "when_to_look": "colds in May"}
    desk.run("save_personal", approved=True, **secret)
    desk.run("save_personal", approved=True, topic="food", text="Secretly eats olives.")
    heard = desk.ask("cold olives and waffles in May", cloud=True)
    assert "Likes waffles" in heard
    for word in ("Had a cold", "olives.", "colds in May", "health"):
        assert word not in heard
    # A local model gets them only in a private chat. Otherwise its answer could carry them on.
    assert "Had a cold" not in desk.ask("a cold in May")
    assert "Had a cold" in desk.ask("a cold in May", private=True)
    assert desk.run("read", topic="food").private_facts == 1
    index = desk.run("index")
    assert [topic.name for topic in index.topics] == ["food"]
    assert index.private_topics == 1
    assert len(desk.run("private", topic="food").facts) == 2


def test_the_same_request_is_remembered_once(desk: Desk) -> None:
    for _ in range(2):
        desk.save("food", "Likes waffles.", request_key="a")
    assert len(desk.run("read", topic="food").facts) == 1


def test_undo(desk: Desk, clock: FakeClock) -> None:
    desk.save("food", "Likes waffles.")
    desk.save("food", "Likes olives.")
    [tile] = desk.modules.tiles()
    assert [row.text for row in tile.rows] == ["Likes olives.", "Likes waffles."]
    button = tile.rows[0].button
    assert button is not None
    desk.runner.run(button.tool, button.input)
    assert [fact.text for fact in desk.run("read", topic="food").facts] == ["Likes waffles."]
    clock.advance(timedelta(days=2))
    assert "nothing new" in desk.instant.answer("forget that").text
    assert desk.modules.tiles() == []
    with pytest.raises(PageError, match="older"):
        desk.run("undo_one", fact_id=1)
    assert "waffles" in desk.recall("waffles")


def test_a_new_fact_replaces_the_one_that_is_no_longer_true(desk: Desk, clock: FakeClock) -> None:
    old = desk.save("devices", "Works on a red laptop.")
    clock.advance(timedelta(days=30))
    with pytest.raises(PageError, match=f"replaces={old.id}"):
        desk.save("devices", "Works on a blue laptop.")
    change = {"replaces": old.id, "request_key": "a"}
    new = desk.save("devices", "Works on a blue laptop.", **change)
    assert desk.save("devices", "Works on a blue laptop.", **change) == new
    assert [fact.text for fact in desk.run("read", topic="devices").facts] == [new.text]
    assert "red" not in desk.recall("Which laptop?")
    assert f"(fact {new.id})" in desk.recall("Which laptop?")
    [tile] = desk.modules.tiles()
    assert tile.rows[0].detail == "devices, instead of: Works on a red laptop."
    desk.instant.answer("forget that")
    assert [fact.text for fact in desk.run("read", topic="devices").facts] == [old.text]


def test_two_similar_facts_can_both_be_true(desk: Desk) -> None:
    desk.save("devices", "Has a red laptop.")
    desk.save("devices", "Has a blue laptop.", replaces=0)
    desk.save("devices", "has a red laptop")
    assert len(desk.run("read", topic="devices").facts) == 2


def test_only_a_current_fact_of_the_same_topic_can_be_replaced(desk: Desk) -> None:
    food = desk.save("food", "Likes waffles.")
    desk.run("save_personal", approved=True, topic="food", text="Secretly eats olives.")
    for wrong in (99, food.id + 1):  # A private fact must not show, not even that it is there.
        with pytest.raises(PageError, match=f"no fact {wrong}"):
            desk.save("food", "Eats no olives.", replaces=wrong)
    with pytest.raises(PageError, match="about food"):
        desk.save("travel", "Likes trains.", replaces=food.id)
    with pytest.raises(ApprovalRequiredError, match="It replaces “Likes waffles"):
        desk.run("save_personal", topic="food", text="Allergic to waffles.", replaces=food.id)


def test_forgetting_a_fact_also_forgets_what_it_replaced(desk: Desk) -> None:
    old = desk.save("food", "Likes waffles.")
    new = desk.save("food", "Dislikes waffles.", replaces=old.id)
    with pytest.raises(ApprovalRequiredError, match="before goes with it"):
        desk.run("forget", fact_id=new.id)
    desk.run("forget", approved=True, fact_id=new.id)
    with desk.modules.database.read() as connection:
        assert connection.execute("SELECT count(*) FROM memory_facts").fetchone()[0] == 0


def test_how_do_you_know_that(desk: Desk, clock: FakeClock) -> None:
    old = desk.save("food", "Likes waffles.", said="Waffles are great")
    clock.advance(timedelta(days=30))
    desk.save("food", "Is tired of waffles.", replaces=old.id, said="No more waffles for me")
    text = desk.instant.answer("how do you know I like waffles?").text
    assert "Is tired of waffles." in text
    assert "“No more waffles for me”" in text
    assert "Before, from" in text
    assert text.endswith("Likes waffles.")
    assert desk.instant.answer("when did I tell you about olives").text == (
        "I remember nothing about that."
    )


def test_private_words_are_not_kept_as_a_source(desk: Desk) -> None:
    desk.save("food", "Likes waffles.", said="My doctor hates it, but I like waffles")
    secret = {"topic": "food", "text": "Secretly eats olives.", "said": "I eat olives at night"}
    desk.run("save_personal", approved=True, **secret)
    assert [item.said for item in desk.run("origin", words="waffles olives").origins] == [
        None,
        None,
    ]


def test_the_chat_adds_the_words_of_the_owner_itself(desk: Desk) -> None:
    router = Router(desk.modules.database, desk.modules.clock, desk.local)
    chat = Chat(desk.modules, desk.runner, desk.instant, router, start=lambda work: work())
    fact = {"topic": "food", "text": "Likes waffles.", "when_to_look": "meals", "said": "Invented"}
    call = Message(Role.MODEL, "", (ToolCall("memory_save", fact),))
    desk.local.replies = [call, Message(Role.MODEL, "Noted.")]
    chat.send("Remember that I like waffles", "1")
    [origin] = desk.run("origin", words="waffles").origins
    assert origin.said == "Remember that I like waffles"


def test_undoing_the_only_fact_of_a_topic_empties_the_index(desk: Desk) -> None:
    desk.save("food", "Likes waffles.")
    assert desk.instant.answer("forget that").text == "Forgotten: Likes waffles."
    assert desk.run("index") == TopicList(topics=[])
    desk.save("food", "Likes tea.", "drinks")
    assert desk.run("index").topics[0].description == "drinks"


def test_forgetting_needs_approval(desk: Desk) -> None:
    fact = desk.save("food", "Likes waffles.")
    with pytest.raises(ApprovalRequiredError, match="waffles"):
        desk.run("forget", fact_id=fact.id)
    for _ in range(2):
        desk.run("forget", approved=True, fact_id=fact.id)
    assert desk.recall("waffles") == ""


def test_the_index_cannot_grow_without_end(desk: Desk) -> None:
    for number in range(40):
        desk.save(f"topic {number}", "Something.")
    with pytest.raises(PageError, match="40 topics"):
        desk.save("one more", "Something.")
    desk.save("topic 1", "Another one.")


def test_export_as_files(desk: Desk, tmp_path: Path) -> None:
    desk.save("food", "Likes waffles.", "meals")
    command = desk.modules.command("memory")
    parser = ArgumentParser()
    command.configure(parser)
    options = parser.parse_args(["export", str(tmp_path / "out")])
    assert "2 files" in command.run(options)
    assert "[food](food.md): meals" in (tmp_path / "out" / "INDEX.md").read_text()
    assert "- Likes waffles." in (tmp_path / "out" / "food.md").read_text()
    with pytest.raises(PageError, match="exists"):
        command.run(options)


def test_the_conversation_goes_on_after_a_restart_without_what_was_private(desk: Desk) -> None:
    def start() -> Chat:
        router = Router(desk.modules.database, desk.modules.clock, desk.local)
        store = StoredTranscript(desk.modules.database, desk.modules.clock, "web")
        return Chat(
            desk.modules, desk.runner, desk.instant, router, lambda work: work(), transcript=store
        )

    chat = start()
    chat.send("I am planting tomatoes", "1")
    chat.set_private(True)
    chat.send("I have a secret", "2")
    chat.set_private(False)
    chat = start()
    assert [line.text for line in chat.view().lines] == ["I am planting tomatoes", "I see."]
    chat.send("What am I planting?", "3")
    assert "I am planting tomatoes" in [item.text for item in desk.local.heard[-4:]]
    chat.clear()
    assert start().view().lines == []
