"""The logic of the ideas module.

A private idea is found only by a request that says it is private. The chat does not let a cloud
model make such a request, so a cloud model learns only how many private ideas there are.
"""

from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import Clock
from page.modules.ideas.models import (
    MOST_IDEAS,
    AddIdea,
    AddNote,
    ChosenIdea,
    Deleted,
    FindIdeas,
    Idea,
    IdeaList,
    RewriteIdea,
    SetAside,
)

RESTS_FOR = timedelta(days=7)
"""An idea that nobody touched for this long is worth another look."""


class Ideas(Protocol):
    """Where ideas are kept."""

    def add(self, request: AddIdea, now: datetime) -> Idea: ...

    def get(self, idea_id: int) -> Idea | None: ...

    def all(self, *, set_aside: bool) -> list[Idea]:
        """Newest first, with their notes."""
        ...

    def add_note(self, request: AddNote, now: datetime) -> None: ...

    def rewrite(self, idea_id: int, text: str, now: datetime) -> None: ...

    def set_aside(self, idea_id: int, since: datetime | None, now: datetime) -> None: ...

    def delete(self, idea_id: int) -> None: ...


class IdeaService:
    def __init__(self, ideas: Ideas, clock: Clock, zone: ZoneInfo) -> None:
        self._ideas = ideas
        self._clock = clock
        self._zone = zone

    def add(self, request: AddIdea) -> Idea:
        return self._ideas.add(request, self._clock.now())

    def find(self, request: FindIdeas) -> IdeaList:
        """Ideas that are not private, and how many private ones fit."""
        found = self._matching(request)
        shown = [idea for idea in found if not idea.private]
        return _listed(shown, hidden=len(found) - len(shown))

    def find_private(self, request: FindIdeas) -> IdeaList:
        return _listed([idea for idea in self._matching(request) if idea.private])

    def add_note(self, request: AddNote) -> Idea:
        self._choose(request)
        self._ideas.add_note(request, self._clock.now())
        return self._choose(request)

    def set_aside(self, request: SetAside) -> Idea:
        idea = self._choose(request)
        if request.aside != (idea.set_aside_at is not None):
            now = self._clock.now()
            self._ideas.set_aside(idea.id, now if request.aside else None, now)
        return self._choose(request)

    def rewrite(self, request: RewriteIdea) -> Idea:
        self._choose(request)
        self._ideas.rewrite(request.idea_id, request.text, self._clock.now())
        return self._choose(request)

    def describe_rewrite(self, request: RewriteIdea) -> str:
        return (
            f"Replace the idea “{self._choose(request).text}” with “{request.text}”. "
            "The old text is lost."
        )

    def delete(self, request: ChosenIdea) -> Deleted:
        """Delete an idea and its notes. Deleting it again is fine."""
        if self._ideas.get(request.idea_id) is not None:
            self._choose(request)
            self._ideas.delete(request.idea_id)
        return Deleted(idea_id=request.idea_id)

    def describe_delete(self, request: ChosenIdea) -> str:
        idea = self._choose(request)
        day = to_local(idea.created_at, self._zone).date()
        notes = f" and its {len(idea.notes)} notes" if idea.notes else ""
        return f"Delete the idea “{idea.text}” of {day}{notes}. This cannot be undone."

    def worth_another_look(self) -> list[str]:
        """One idea that has rested for a while. Another one every day."""
        now = self._clock.now()
        rested = [
            idea
            for idea in self._ideas.all(set_aside=False)
            if not idea.private and now - idea.touched_at >= RESTS_FOR
        ]
        if not rested:
            return []
        day = to_local(now, self._zone).date().toordinal()
        return [rested[day % len(rested)].text]

    def _matching(self, request: FindIdeas) -> list[Idea]:
        words = request.search.casefold().split()
        return [
            idea
            for idea in self._ideas.all(set_aside=request.set_aside)
            if all(word in _everything(idea) for word in words)
        ]

    def _choose(self, request: ChosenIdea) -> Idea:
        idea = self._ideas.get(request.idea_id)
        if idea is None or (idea.private and not request.private):
            raise PageError(
                "idea_unknown", f"There is no idea {request.idea_id}, or it is a private one."
            )
        return idea


def _listed(ideas: list[Idea], hidden: int = 0) -> IdeaList:
    return IdeaList(
        ideas=ideas[:MOST_IDEAS],
        more=max(0, len(ideas) - MOST_IDEAS),
        private_ideas_not_shown=hidden,
    )


def _everything(idea: Idea) -> str:
    return "\n".join([idea.text, idea.topic, *idea.notes]).casefold()
