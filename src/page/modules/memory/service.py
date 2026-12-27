"""The logic of the memory.

It is organised like a folder of notes with a table of contents. The index holds one line per topic
and goes to the model with every question. The facts of a topic are read only when they are needed:
because the model opens the topic, or because their words fit the question. So the memory can grow
without making every question longer.

A fact that is no longer true is replaced, not deleted: only the new one is used, and the old one is
kept to tell what was true before. Saving something that sounds like an older fact asks the model
which of the two it is.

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
from page.core.words import stems
from page.modules.memory.models import (
    ChosenFact,
    Deleted,
    Fact,
    FactList,
    FindFacts,
    NoInput,
    Origin,
    OriginList,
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
_LONGEST_QUOTE = 300
_MOST_ORIGINS = 3
_SAME_THING = 0.5
"""The share of words that two facts have in common if they are probably about the same thing."""
_IN_MANY_FACTS = stems("owner user prefers likes wants uses")
_SHOWN_ROWS = 4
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
    ) -> Fact | None:
        """None if the fact that it should replace is not in use."""
        ...

    def all(self) -> list[Fact]:
        """Every fact in use, oldest first."""
        ...

    def origin(self, fact: Fact) -> Origin: ...

    def undo(self, fact_id: int, now: datetime) -> None:
        """Also brings back what it replaced."""
        ...

    def delete(self, fact_id: int) -> None:
        """Also deletes what it replaced."""
        ...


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
        old = self._replaced(request)
        instead = f"It replaces “{old.text}” " if old else ""
        return (
            f"Remember this under “{request.topic}”: “{request.text}” {instead}"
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

    def origins(self, request: FindFacts) -> OriginList:
        """When the owner said something, in which words, and what was true before."""
        found = _matching(request.words, self._facts.all())[:_MOST_ORIGINS]
        return OriginList(origins=[self._facts.origin(fact) for fact in found])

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
        older = " What was true before goes with it." if self._facts.origin(fact).earlier else ""
        return f"Forget this about “{fact.topic}”: “{fact.text}”{older} This cannot be undone."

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
            text = "\n".join(f"- {fact.topic}: {fact.text} (fact {fact.id})" for fact in fitting)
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
                self._detail(fact),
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

    def _detail(self, fact: Fact) -> str:
        earlier = self._facts.origin(fact).earlier
        return f"{fact.topic}, instead of: {earlier[0].text}" if earlier else fact.topic

    def _replaced(self, request: SaveFact) -> Fact | None:
        """The fact that this one replaces. Refuses if the model has to say first which it is."""
        # What stays hidden from the model must not show in an error either.
        visible = [fact for fact in self._facts.all() if request.private or not fact.private]
        if request.replaces:
            old = next((fact for fact in visible if fact.id == request.replaces), None)
            if old is None:
                raise PageError("memory_unknown", f"There is no fact {request.replaces}.")
            if old.topic != request.topic:
                raise PageError(
                    "memory_other_topic", f"Fact {old.id} is about {old.topic}: “{old.text}”"
                )
            return old
        if request.replaces is None:
            for fact in reversed(visible):
                if fact.topic == request.topic and _about_the_same(fact.text, request.text):
                    raise PageError(
                        "memory_similar",
                        f"Nothing is saved yet. Fact {fact.id} says: “{fact.text}” Call this"
                        f" again with replaces={fact.id} if that is no longer true, or with"
                        " replaces=0 if both are true.",
                    )
        return None

    def _save(self, request: SaveFact, *, private: bool) -> Fact:
        for fact in self._facts.all():
            if (fact.topic, fact.private) == (request.topic, private) and _same_words(
                fact.text, request.text
            ):
                return fact
        self._replaced(request)
        said = request.said
        if private or request.private or not said or _PERSONAL.search(said):
            said = None
        request = request.model_copy(update={"said": said and said[:_LONGEST_QUOTE]})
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
                # Small models often forget it. The name of the topic says enough.
                about = f"anything about {request.topic}"
                request = request.model_copy(update={"when_to_look": about})
            if private or _PERSONAL.search(f"{request.topic} {request.when_to_look}"):
                # The line in the index goes to every model, so it must not give anything away.
                request = request.model_copy(update={"when_to_look": ""})
        description = known.description if known else request.when_to_look
        saved = self._facts.save(request, description, self._clock.now(), private=private)
        if saved is None:
            raise PageError("memory_unknown", f"There is no fact {request.replaces}.")
        return saved

    def _read(self, request: ReadTopic, *, private: bool) -> FactList:
        if request.topic not in {topic.name for topic in self._facts.topics()}:
            raise PageError("memory_unknown", f"There is no topic called {request.topic}.")
        facts = [fact for fact in self._facts.all() if fact.topic == request.topic]
        shown = [fact for fact in facts if private or not fact.private]
        return FactList(facts=shown, private_facts=len(facts) - len(shown))

    def _get(self, fact_id: int) -> Fact | None:
        return next((fact for fact in self._facts.all() if fact.id == fact_id), None)


def _same_words(one: str, other: str) -> bool:
    return one.casefold().rstrip(" .") == other.casefold().rstrip(" .")


def _about_the_same(one: str, other: str) -> bool:
    """Whether one fact may be a newer version of the other."""
    first, second = stems(one) - _IN_MANY_FACTS, stems(other) - _IN_MANY_FACTS
    shorter = min(len(first), len(second))
    return shorter > 0 and len(first & second) / shorter >= _SAME_THING


def _matching(text: str, facts: Sequence[Fact]) -> list[Fact]:
    """The facts that share the most words with a text, best first. Rare words count more."""
    wanted = stems(text)
    contents = [(fact, stems(f"{fact.topic} {fact.text}")) for fact in facts]
    scored: list[tuple[float, Fact]] = []
    for fact, words in contents:
        score = sum(1 / sum(word in other for _, other in contents) for word in wanted & words)
        if score:
            scored.append((score, fact))
    scored.sort(key=lambda item: (-item[0], -item[1].id))
    return [fact for _, fact in scored]
