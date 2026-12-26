"""The logic of the advisor.

While a conversation with the advisor is open, everything said in the chat is private: only a model
on the owner's hardware may answer. The advisor remembers only what the owner approved, word for
word.
"""

from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import Clock
from page.core.registry import Guidance
from page.modules.advisor.models import (
    Forget,
    Forgotten,
    Memory,
    MemoryList,
    NoInput,
    Remember,
    Talk,
)

ENDS_AFTER = timedelta(hours=3)
"""A conversation that rests for this long is over."""
_LONGEST_MEMORY = 4000
_HOW = """\
The owner is talking to you as their life advisor. Be a warm, honest and calm sparring partner:
- Listen first. Say in one sentence what you understood, then ask one question if you need to.
- Help them see their options, with what speaks for and against each. The decision is theirs.
- Connect what they say to the goals and values below. Say so kindly if the two do not fit together.
- Suggest at most one small next step, and only if they want one.
- Do not flatter, preach or diagnose. Say when you do not know.
- You are not a doctor, therapist, lawyer or financial adviser. In such matters say so, and suggest
  asking a real one.
- If they may be in danger or think about harming themselves, take it seriously. Say that you are
  concerned, and ask them to call the local emergency number or a crisis line now, or to be with
  somebody they trust. Do this before anything else.
- If something is worth remembering for later talks, call advisor_remember. The owner decides."""


class Memories(Protocol):
    """Where the advisor's memory is kept."""

    def add(self, request: Remember, now: datetime) -> Memory: ...

    def get(self, memory_id: int) -> Memory | None: ...

    def all(self) -> list[Memory]: ...

    def delete(self, memory_id: int) -> None: ...

    def talk_touched_at(self) -> datetime | None:
        """When the open conversation was last used, or None if there is none."""
        ...

    def touch_talk(self, now: datetime | None) -> None:
        """Open the conversation or keep it open. None ends it."""
        ...


class AdvisorService:
    def __init__(self, memories: Memories, clock: Clock, zone: ZoneInfo) -> None:
        self._memories = memories
        self._clock = clock
        self._zone = zone

    def start(self, request: NoInput) -> Talk:
        del request
        self._memories.touch_talk(self._clock.now())
        return Talk(open=True)

    def end(self, request: NoInput) -> Talk:
        del request
        self._memories.touch_talk(None)
        return Talk(open=False)

    def remember(self, request: Remember) -> Memory:
        return self._memories.add(request, self._clock.now())

    def describe_remember(self, request: Remember) -> str:
        return f"Let the advisor remember this {request.kind.value}: “{request.text}”."

    def memory(self, request: NoInput) -> MemoryList:
        del request
        return MemoryList(memories=self._memories.all())

    def forget(self, request: Forget) -> Forgotten:
        """Forget one thing. Forgetting it again is fine."""
        self._memories.delete(request.memory_id)
        return Forgotten(memory_id=request.memory_id)

    def describe_forget(self, request: Forget) -> str:
        memory = self._memories.get(request.memory_id)
        if memory is None:
            raise PageError("memory_unknown", f"There is no memory {request.memory_id}.")
        return (
            f"Forget this {memory.kind.value} of "
            f"{to_local(memory.created_at, self._zone):%Y-%m-%d}: “{memory.text}”. "
            "This cannot be undone."
        )

    def guidance(self) -> Guidance | None:
        """What the chat model must know while the conversation is open."""
        now = self._clock.now()
        touched = self._memories.talk_touched_at()
        if touched is None or now - touched > ENDS_AFTER:
            return None
        self._memories.touch_talk(now)
        known = "\n".join(
            f"- {memory.kind.value}: {memory.text}" for memory in self._memories.all()
        )[-_LONGEST_MEMORY:]
        about = f"What you may remember about the owner:\n{known}" if known else ""
        return Guidance(f"{_HOW}\n\n{about}".strip(), private=True, conversation=True)
