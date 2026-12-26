"""The logic of brainstorming.

The thinking is done by the chat's model. This module tells it how to behave while a session is
active, asks for a strong model, and keeps what is worth keeping, so that a session can go on days
later.
"""

from datetime import datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import Clock
from page.core.registry import Guidance
from page.modules.brainstorm.models import (
    HIDDEN,
    AddNote,
    ChosenSession,
    Deleted,
    FinishSession,
    ListSessions,
    Session,
    SessionList,
    SessionView,
    StartSession,
)

RESTS_AFTER = timedelta(hours=3)
"""A session that nobody used for this long is no longer active. It can be continued."""
MOST_LISTED = 20
_LONGEST_MEMORY = 6000
_HOW = """\
You are now the owner's thinking partner in a brainstorming session. Think with them:
- Ask one question at a time, and only if the answer would change where this goes.
- Offer different angles: turn the problem around, borrow from another field, or make it ten times
  smaller or bigger.
- Be honest. If an idea is weak, say so and why, and what would make it stronger. Do not flatter.
- Build on what they say in their own words. Do not turn everything into a list of tasks.
- Keep answers short, so that it stays a conversation.
- When something is decided or becomes clear, call brainstorm_note.
- When the owner likes an idea and wants to keep it, save it with ideas_add, if you have that tool.
- When the owner is done, call brainstorm_finish with a summary."""


class Sessions(Protocol):
    """Where sessions are kept."""

    def start(self, request: StartSession, now: datetime) -> Session:
        """Save a new session and make it the only active one."""
        ...

    def get(self, session_id: int) -> Session | None: ...

    def active(self) -> Session | None: ...

    def recent(self, limit: int) -> list[Session]: ...

    def activate(self, session_id: int | None, now: datetime) -> None:
        """Make this the only active session, or none."""
        ...

    def touch(self, session_id: int, now: datetime, *, private: bool) -> None:
        """Remember that it was used. Once private, it stays private."""
        ...

    def add_note(
        self, session_id: int, kind: str, text: str, request_key: str | None, now: datetime
    ) -> None: ...

    def delete(self, session_id: int) -> None: ...


class BrainstormService:
    def __init__(self, sessions: Sessions, clock: Clock, zone: ZoneInfo) -> None:
        self._sessions = sessions
        self._clock = clock
        self._zone = zone

    def start(self, request: StartSession) -> SessionView:
        session = self._sessions.start(request, self._clock.now())
        return self._view(session, private=request.private)

    def resume(self, request: ChosenSession) -> SessionView:
        """Go on with an earlier session. The model gets its notes through `guidance`."""
        self._get(request.session_id)
        self._sessions.activate(request.session_id, self._clock.now())
        return self._view(self._get(request.session_id), private=request.private)

    def add_note(self, request: AddNote) -> SessionView:
        return self._keep("note", request.text, request)

    def finish(self, request: FinishSession) -> SessionView:
        now = self._clock.now()
        view = self._keep("summary", request.summary, request)
        self._sessions.activate(None, now)
        return view.model_copy(update={"active": False})

    def pause(self, request: ListSessions) -> SessionList:
        """Leave the session without a summary. Its notes stay."""
        self._sessions.activate(None, self._clock.now())
        return self.show(request)

    def show(self, request: ListSessions) -> SessionList:
        return SessionList(
            sessions=[
                self._view(session, private=request.private)
                for session in self._sessions.recent(MOST_LISTED)
            ]
        )

    def delete(self, request: ChosenSession) -> Deleted:
        """Delete a session and its notes. Deleting it again is fine."""
        self._sessions.delete(request.session_id)
        return Deleted(session_id=request.session_id)

    def describe_delete(self, request: ChosenSession) -> str:
        view = self._view(self._get(request.session_id), private=request.private)
        return (
            f"Delete the brainstorming session “{view.topic}”, last used on "
            f"{view.last_used_local_day}, with {view.notes} notes. This cannot be undone."
        )

    def guidance(self) -> Guidance | None:
        """What the chat model must know while a session is active."""
        session = self._current()
        if session is None:
            return None
        self._sessions.touch(session.id, self._clock.now(), private=False)
        notes = "\n".join(f"- {note}" for note in session.notes)[-_LONGEST_MEMORY:]
        earlier = f"\n\nNotes so far:\n{notes}" if notes else ""
        return Guidance(
            f"{_HOW}\n\nThe topic is: {session.topic}{earlier}",
            strong=True,
            private=session.private,
            conversation=True,
        )

    def _keep(self, kind: str, text: str, request: AddNote | FinishSession) -> SessionView:
        session = self._current()
        if session is None:
            raise PageError("brainstorm_none", "No brainstorming session is active.")
        now = self._clock.now()
        self._sessions.add_note(session.id, kind, text, request.request_key, now)
        self._sessions.touch(session.id, now, private=request.private)
        return self._view(self._get(session.id), private=request.private)

    def _current(self) -> Session | None:
        session = self._sessions.active()
        if session is None or self._clock.now() - session.touched_at > RESTS_AFTER:
            return None
        return session

    def _get(self, session_id: int) -> Session:
        session = self._sessions.get(session_id)
        if session is None:
            raise PageError(
                "brainstorm_unknown", f"There is no brainstorming session {session_id}."
            )
        return session

    def _view(self, session: Session, *, private: bool) -> SessionView:
        current = self._current()
        return SessionView(
            id=session.id,
            topic=HIDDEN if session.private and not private else session.topic,
            last_used_local_day=f"{to_local(session.touched_at, self._zone):%Y-%m-%d}",
            active=current is not None and current.id == session.id,
            notes=len(session.notes),
        )
