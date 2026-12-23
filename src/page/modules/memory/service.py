"""The logic of the memory.

It is organised like a folder of notes with a table of contents. The index holds one line per topic
and goes to the model with every question. The facts of a topic are read only when they are needed:
because the model opens the topic, or because their words fit the question. So the memory can grow
without making every question longer.

Everyday facts are saved at once and can be undone. Personal ones need the owner's approval, and
cloud models never get them.
"""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Protocol

from page.core.errors import PageError
from page.core.ports import Clock
from page.core.registry import Button, Place, Row, Tile
from page.modules.memory.models import (
    ChosenFact,
    Deleted,
    Fact,
    FactList,
    FindFacts,
    NoInput,
    ReadTopic,
    SaveFact,
    Topic,
    TopicList,
    Undone,
)

UNDO_WITHIN = timedelta(days=1)
MOST_TOPICS = 40
"""Every topic costs a line in every question, so there is a limit."""
MOST_RECALLED = 5
_LONGEST_RECALL = 1200
_SHOWN_ROWS = 4
_WORD = re.compile(r"[^\W_]{3,}")
_COMMON = frozenset(
    re.findall(
        r"\w+",
        """
        about after again also and any are ask been but can could did does for from get give
        had has have her him his how into its just know let like make may more most much need
        new not now one our out please should show some tell than that the their them then
        there these they thing things this today tomorrow use very want was way were what
        when where which who why will with would yes yesterday you your
        """,
    )
)
# A net under the model's own judgement, not a replacement for it.
_PERSONAL = re.compile(
    r"(?i)\b(?:password|passcode|pin code|salary|income|debts?|loan|mortgage|bank|iban|credit card|"
    r"diagnos\w*|illness|disease|medication|medicine|therap\w*|depress\w*|anxi\w*|pregnan\w*|"
    r"religio\w*|sexual\w*|addict\w*|allerg\w*|doctor|hospital|girlfriend|boyfriend|wife|husband|"
    r"partner|mother|father|mum|mom|dad|sister|brother|address|phone number|birthday)\b"
)


class Facts(Protocol):
    """Where the memory is kept."""

    def topics(self) -> list[Topic]: ...

    def save(
        self, request: SaveFact, description: str, now: datetime, *, private: bool
    ) -> Fact: ...

    def all(self) -> list[Fact]:
        """Every fact in use, oldest first."""
        ...

    def undo(self, fact_id: int, now: datetime) -> None: ...

    def delete(self, fact_id: int) -> None: ...


class MemoryService:
    def __init__(self, facts: Facts, clock: Clock) -> None:
        self._facts = facts
        self._clock = clock

    def save(self, request: SaveFact) -> Fact:
        """Remember an everyday fact at once."""
        if request.private or _PERSONAL.search(request.text):
            raise PageError(
                "memory_personal",
                "This is personal, so the owner has to approve it. Use memory_save_personal.",
            )
        return self._save(request, private=False)

    def save_personal(self, request: SaveFact) -> Fact:
        return self._save(request, private=True)

    def describe_personal(self, request: SaveFact) -> str:
        return (
            f"Remember this under “{request.topic}”: “{request.text}” "
            "Only a model on your own hardware will get to see it."
        )

    def index(self, request: NoInput) -> TopicList:
        del request
        topics = self._facts.topics()
        shown = [topic for topic in topics if topic.facts]
        return TopicList(topics=shown, private_topics=len(topics) - len(shown))

    def read(self, request: ReadTopic) -> FactList:
        return self._read(request, private=False)

    def read_private(self, request: ReadTopic) -> FactList:
        return self._read(request, private=True)

    def find(self, request: FindFacts) -> FactList:
        found = _matching(request.words, [fact for fact in self._facts.all() if not fact.private])
        return FactList(facts=found)

    def undo(self, request: NoInput) -> Undone:
        """Take back what was remembered last, if that was not long ago."""
        del request
        now = self._clock.now()
        latest = max(self._facts.all(), key=lambda fact: fact.id, default=None)
        if latest is None or now - latest.created_at > UNDO_WITHIN:
            return Undone(text=None)
        self._facts.undo(latest.id, now)
        return Undone(text=latest.text)

    def undo_one(self, request: ChosenFact) -> Undone:
        """Take back one recent fact. Doing it again is fine."""
        fact = self._get(request.fact_id)
        if fact is None:
            return Undone(text=None)
        now = self._clock.now()
        if now - fact.created_at > UNDO_WITHIN:
            raise PageError("memory_old", "That is older than a day. Use memory_forget for it.")
        self._facts.undo(fact.id, now)
        return Undone(text=fact.text)

    def forget(self, request: ChosenFact) -> Deleted:
        """Forget one fact for good. Forgetting it again is fine."""
        self._facts.delete(request.fact_id)
        return Deleted(fact_id=request.fact_id)

    def describe_forget(self, request: ChosenFact) -> str:
        fact = self._get(request.fact_id)
        if fact is None:
            raise PageError("memory_unknown", f"There is no fact {request.fact_id}.")
        return f"Forget this about “{fact.topic}”: “{fact.text}” This cannot be undone."

    def recall(self, question: str, private: bool) -> str:
        """The index, and the facts whose words fit the question."""
        topics = self._facts.topics()
        if not topics:
            return ""
        facts = [fact for fact in self._facts.all() if private or not fact.private]
        lines = [
            f"- {topic.name}: {topic.description or 'no description'}"
            for topic in topics
            if topic.facts or private
        ]
        parts: list[str] = []
        if lines:
            parts.append(
                "Index of what you remember about the owner. Read a topic with memory_read when its"
                " line fits what is being talked about:\n" + "\n".join(lines)
            )
        fitting = _matching(question, facts)[:MOST_RECALLED]
        if fitting:
            text = "\n".join(f"- {fact.topic}: {fact.text}" for fact in fitting)
            parts.append(f"From your memory, perhaps useful now:\n{text[:_LONGEST_RECALL]}")
        return "\n\n".join(parts)

    def tile(self) -> Tile:
        """What was remembered lately, so that a mistake is noticed and can be undone."""
        now = self._clock.now()
        recent = [
            fact for fact in reversed(self._facts.all()) if now - fact.created_at <= UNDO_WITHIN
        ]
        rows = [
            Row(
                fact.text,
                fact.topic,
                button=Button("Undo", "memory_undo_one", {"fact_id": fact.id}),
            )
            for fact in recent[:_SHOWN_ROWS]
        ]
        return Tile("Newly remembered", rows, Place.YOU)

    def export(self) -> dict[str, str]:
        """The memory as Markdown files: an index, and one file per topic."""
        facts = self._facts.all()
        files: dict[str, str] = {}
        index = ["# What P.A.G.E remembers", ""]
        for topic in self._facts.topics():
            own = [fact for fact in facts if fact.topic == topic.name]
            name = f"{topic.name.replace(' ', '_')}.md"
            index.append(f"- [{topic.name}]({name}): {topic.description or 'no description'}")
            lines = [f"- {item.text}{' (private)' if item.private else ''}" for item in own]
            files[name] = "\n".join([f"# {topic.name}", "", *lines, ""])
        # Last, so that a topic called "index" cannot replace it.
        files["INDEX.md"] = "\n".join([*index, ""])
        return files

    def _save(self, request: SaveFact, *, private: bool) -> Fact:
        topics = {topic.name: topic for topic in self._facts.topics()}
        known = topics.get(request.topic)
        if known is None:
            if len(topics) >= MOST_TOPICS:
                raise PageError(
                    "memory_topics_full",
                    f"There are {MOST_TOPICS} topics already. Use one of these:"
                    f" {', '.join(name for name, topic in topics.items() if topic.facts)}.",
                )
            if not request.when_to_look:
                raise PageError(
                    "memory_no_description",
                    f"“{request.topic}” is a new topic. Say in when_to_look when it is worth"
                    " reading, or use a topic from the index.",
                )
            if private or _PERSONAL.search(request.when_to_look):
                # The line in the index goes to every model, so it must not give anything away.
                request = request.model_copy(update={"when_to_look": ""})
        description = known.description if known else request.when_to_look
        return self._facts.save(request, description, self._clock.now(), private=private)

    def _read(self, request: ReadTopic, *, private: bool) -> FactList:
        if request.topic not in {topic.name for topic in self._facts.topics()}:
            raise PageError("memory_unknown", f"There is no topic called {request.topic}.")
        facts = [fact for fact in self._facts.all() if fact.topic == request.topic]
        shown = [fact for fact in facts if private or not fact.private]
        return FactList(facts=shown, private_facts=len(facts) - len(shown))

    def _get(self, fact_id: int) -> Fact | None:
        return next((fact for fact in self._facts.all() if fact.id == fact_id), None)


def _matching(text: str, facts: Sequence[Fact]) -> list[Fact]:
    """The facts that share the most words with a text, best first. Rare words count more."""
    wanted = _stems(text)
    contents = [(fact, _stems(f"{fact.topic} {fact.text}")) for fact in facts]
    scored: list[tuple[float, Fact]] = []
    for fact, words in contents:
        score = sum(1 / sum(word in other for _, other in contents) for word in wanted & words)
        if score:
            scored.append((score, fact))
    scored.sort(key=lambda item: (-item[0], -item[1].id))
    return [fact for _, fact in scored]


def _stems(text: str) -> set[str]:
    """The words that mean something, cut so that "running" and "runs" have a chance to meet."""
    words = (word.casefold() for word in _WORD.findall(text))
    return {_stem(word) for word in words if word not in _COMMON}


def _stem(word: str) -> str:
    for ending in ("ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            break
    doubled = word[-2:-1] == word[-1:]
    return word[:-1] if doubled or (len(word) > 3 and word[-1] in "ey") else word
