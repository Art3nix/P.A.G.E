"""The logic of the focus timer.

No background process counts down. A session stores when it was last resumed, and everything else is
worked out from the clock when somebody looks. So a timer survives restarts, and one whose time ran
out while nobody looked still ends at the right moment.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import Clock
from page.core.registry import Button, Place, Row, Tile
from page.modules.focus.models import (
    ChosenSession,
    Deleted,
    DeleteFocus,
    FocusStatus,
    FocusToday,
    NoInput,
    Session,
    SessionView,
    StartFocus,
    Status,
)


class Sessions(Protocol):
    """Where sessions are kept."""

    def add(
        self, task: str, planned: int, now: datetime, request_key: str | None
    ) -> Session | None:
        """Save a new running session. None if another one is open."""
        ...

    def replace(self, old: Session, new: Session) -> bool:
        """Save a change. False if the session is no longer as it was in `old`."""
        ...

    def get(self, session_id: int) -> Session | None: ...

    def by_request(self, request_key: str) -> Session | None: ...

    def open(self) -> Session | None: ...

    def started_between(self, start: datetime, end: datetime) -> list[Session]: ...

    def delete(self, session_id: int) -> None: ...


class FocusService:
    def __init__(self, sessions: Sessions, clock: Clock, zone: ZoneInfo) -> None:
        self._sessions = sessions
        self._clock = clock
        self._zone = zone

    def start(self, request: StartFocus) -> SessionView:
        now = self._clock.now()
        if request.request_key is not None:
            earlier = self._sessions.by_request(request.request_key)
            if earlier is not None:
                return _view(earlier, now)
        self._close_expired(now)
        session = self._sessions.add(request.task, request.minutes * 60, now, request.request_key)
        if session is None:
            raise PageError(
                "focus_already_running", "A focus session is already open. Finish it first."
            )
        return _view(session, now)

    def pause(self, request: ChosenSession) -> SessionView:
        now = self._clock.now()
        session = self._choose(request, now)
        if session.status is Status.RUNNING:
            session = self._save(
                session,
                status=Status.PAUSED,
                worked_seconds=_worked(session, now),
                resumed_at=None,
            )
        return _view(session, now)

    def resume(self, request: ChosenSession) -> SessionView:
        now = self._clock.now()
        session = self._choose(request, now)
        if session.status is Status.PAUSED:
            session = self._save(session, status=Status.RUNNING, resumed_at=now)
        return _view(session, now)

    def finish(self, request: ChosenSession) -> SessionView:
        now = self._clock.now()
        session = self._choose(request, now, finished_is_fine=True)
        if session.status is not Status.FINISHED:
            session = self._save(
                session,
                status=Status.FINISHED,
                worked_seconds=_worked(session, now),
                resumed_at=None,
                finished_at=now,
            )
        return _view(session, now)

    def status(self, request: NoInput) -> FocusStatus:
        del request
        now = self._clock.now()
        session = self._sessions.open()
        if session is None:
            return FocusStatus(session=None)
        view = _view(session, now)
        return FocusStatus(session=None if view.status is Status.FINISHED else view)

    def tile(self) -> Tile:
        """The open timer, or nothing."""
        session = self.status(NoInput()).session
        if session is None:
            return Tile("Focus", [], Place.YOU)
        minutes = f"{round(session.remaining_seconds / 60)} min"
        share = session.worked_seconds / session.planned_seconds
        stop = Button("Finish", "focus_finish", {"session_id": session.id})
        state = "paused" if session.status is Status.PAUSED else "left"
        row = Row(session.task or "Focus session", state, minutes, min(1.0, share), button=stop)
        return Tile("Focus", [row], Place.YOU)

    def today(self, request: NoInput) -> FocusToday:
        """Sessions that started today in the owner's time zone, newest first."""
        del request
        now = self._clock.now()
        day = to_local(now, self._zone).date()
        start, end = (
            datetime.combine(date, time.min, self._zone).astimezone(UTC)
            for date in (day, day + timedelta(days=1))
        )
        views = [_view(session, now) for session in self._sessions.started_between(start, end)]
        return FocusToday(sessions=views, worked_seconds=sum(view.worked_seconds for view in views))

    def delete(self, request: DeleteFocus) -> Deleted:
        """Delete a session. Deleting it again is fine."""
        self._sessions.delete(request.session_id)
        return Deleted(session_id=request.session_id)

    def describe_delete(self, request: DeleteFocus) -> str:
        session = _view(self._get(request.session_id), self._clock.now())
        started = to_local(session.started_at, self._zone)
        return (
            f"Delete the focus session “{session.task or 'no task'}” that started on "
            f"{started:%Y-%m-%d} at {started:%H:%M}, with {session.worked_seconds // 60} minutes "
            "worked. This cannot be undone."
        )

    def _choose(
        self, request: ChosenSession, now: datetime, *, finished_is_fine: bool = False
    ) -> Session:
        self._close_expired(now)
        if request.session_id is None:
            session = self._sessions.open()
            if session is None:
                raise PageError("focus_none", "No focus session is open.")
            return session
        session = self._get(request.session_id)
        if session.status is Status.FINISHED and not finished_is_fine:
            raise PageError("focus_finished", "That focus session is already finished.")
        return session

    def _get(self, session_id: int) -> Session:
        session = self._sessions.get(session_id)
        if session is None:
            raise PageError("focus_unknown", "There is no such focus session.")
        return session

    def _close_expired(self, now: datetime) -> None:
        session = self._sessions.open()
        if session is not None:
            settled = _settle(session, now)
            if settled is not session:
                # If this fails, somebody else has just changed it, which is just as good.
                self._sessions.replace(session, settled)

    def _save(self, session: Session, **changes: object) -> Session:
        changed = session.model_copy(update=changes)
        if not self._sessions.replace(session, changed):
            raise PageError("focus_changed", "The session has just changed. Try again.")
        return changed


def _worked(session: Session, now: datetime) -> int:
    if session.resumed_at is None:
        return session.worked_seconds
    # A clock that was set back must not take away time that was worked.
    since = max(0, int((now - session.resumed_at).total_seconds()))
    return min(session.planned_seconds, session.worked_seconds + since)


def _settle(session: Session, now: datetime) -> Session:
    """End a running session whose time is up, at the moment it ran out."""
    if session.resumed_at is None or _worked(session, now) < session.planned_seconds:
        return session
    left = timedelta(seconds=session.planned_seconds - session.worked_seconds)
    return session.model_copy(
        update={
            "status": Status.FINISHED,
            "worked_seconds": session.planned_seconds,
            "finished_at": session.resumed_at + left,
            "resumed_at": None,
        }
    )


def _view(session: Session, now: datetime) -> SessionView:
    session = _settle(session, now)
    worked = _worked(session, now)
    return SessionView(
        id=session.id,
        task=session.task,
        status=session.status,
        planned_seconds=session.planned_seconds,
        worked_seconds=worked,
        remaining_seconds=session.planned_seconds - worked,
        started_at=session.started_at,
        finished_at=session.finished_at,
    )
