"""Decides which model answers, and keeps private text away from the cloud.

There are up to three models: a local one, a fast one in the cloud and a strong one in the cloud.
The rules are in `Router.routes`, and nowhere else. No model takes part in the decision.
"""

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from page.core.clock import from_storage, to_local, to_storage
from page.core.db import Database
from page.core.errors import PageError
from page.core.ports import Clock
from page.core.provider import (
    Message,
    ModelProvider,
    QuotaError,
    Stop,
    ToolSpec,
)
from page.core.redact import redact, redact_values

QUOTA_ZONE = ZoneInfo("America/Los_Angeles")
"""Google starts a new day of quota at midnight there."""
ASSUMED_FAST_LIMIT = 200
ASSUMED_STRONG_LIMIT = 20
"""Requests a day. Used to hold back background work until the service has said what the real limit
is. Google shows it only in the owner's account. In autumn 2026 people reported 20 for the strong
model and 500 for the fast one."""
_MODE = "model_mode"


class Mode(StrEnum):
    """What the owner chose on the page."""

    AUTO = "auto"
    LOCAL = "local"
    CLOUD = "cloud"


class Reason(StrEnum):
    """Why a model was picked. The names go to the log."""

    PRIVATE = "private"
    CHOSEN_LOCAL = "chosen_local"
    CHOSEN_CLOUD = "chosen_cloud"
    ASKED_CLOUD = "asked_cloud"
    NEEDS_STRONG = "needs_strong"
    LOCAL_FIRST = "local_first"
    NO_LOCAL = "no_local"
    FALLBACK = "fallback"
    QUOTA = "quota"
    BACKGROUND = "background"


EXPLAINED = {
    Reason.PRIVATE: "private, stays local",
    Reason.CHOSEN_LOCAL: "you chose local",
    Reason.CHOSEN_CLOUD: "you chose the cloud",
    Reason.ASKED_CLOUD: "you asked for the cloud",
    Reason.NEEDS_STRONG: "this needs a stronger model",
    Reason.LOCAL_FIRST: "local comes first",
    Reason.NO_LOCAL: "no local model is set up",
    Reason.FALLBACK: "the first choice did not work",
    Reason.QUOTA: "the free cloud quota is used up",
    Reason.BACKGROUND: "background work",
}


@dataclass(frozen=True)
class Route:
    """One model to try, and why."""

    provider: ModelProvider
    cloud: bool
    reason: Reason


@dataclass(frozen=True)
class Usage:
    """How much of a cloud model's free quota is used today."""

    model: str
    used: int
    limit: int | None
    """None until the service has said it."""
    blocked_until: datetime | None


class Router:
    def __init__(
        self,
        database: Database,
        clock: Clock,
        local: ModelProvider | None = None,
        fast: ModelProvider | None = None,
        strong: ModelProvider | None = None,
    ) -> None:
        self._database = database
        self._clock = clock
        self._local = local
        self._fast = fast
        self._strong = strong

    @property
    def has_local(self) -> bool:
        return self._local is not None

    @property
    def has_cloud(self) -> bool:
        return self._fast is not None or self._strong is not None

    @property
    def mode(self) -> Mode:
        """The owner's choice. It is stored, so it holds everywhere and after a restart."""
        try:
            with self._database.read() as connection:
                row = connection.execute(
                    "SELECT value FROM core_choices WHERE name = ?", (_MODE,)
                ).fetchone()
        except sqlite3.OperationalError:
            raise PageError(
                "migrations_pending", "The database needs an update. Run `page migrate`."
            ) from None
        return Mode(row["value"]) if row else Mode.AUTO

    def set_mode(self, mode: Mode) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO core_choices (name, value) VALUES (?, ?)"
                " ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                (_MODE, mode.value),
            )

    def routes(
        self, *, private: bool = False, strong: bool = False, asked_cloud: bool = False
    ) -> list[Route]:
        """The models to try, best first. Raises PageError if none may be used.

        Private text only ever gets the local model, whatever else is set.
        """
        local = [self._local] if self._local else []
        cloud = [model for model in (self._fast, self._strong) if model]
        if strong:
            cloud.reverse()
        if private:
            return _require(
                [Route(model, False, Reason.PRIVATE) for model in local],
                "This is private, so only a local model may answer, and none is set up.",
            )
        mode = self.mode
        if mode is Mode.LOCAL and not asked_cloud:
            return _require(
                [Route(model, False, Reason.CHOSEN_LOCAL) for model in local],
                "You chose local only, and no local model is set up.",
            )
        if not local and not cloud:
            raise PageError("model_none", "I don't understand that, and no model is set up.")
        if asked_cloud or mode is Mode.CLOUD:
            why = Reason.ASKED_CLOUD if asked_cloud else Reason.CHOSEN_CLOUD
        elif strong:
            why = Reason.NEEDS_STRONG
        elif local:
            why = Reason.LOCAL_FIRST
        else:
            why = Reason.NO_LOCAL
        free = [Route(model, True, why) for model in cloud if not self._is_blocked(model)]
        if why is Reason.LOCAL_FIRST:
            return [
                *(Route(model, False, why) for model in local),
                *(replace(route, reason=Reason.FALLBACK) for route in free),
            ]
        if not cloud and asked_cloud:
            raise PageError("model_none", "No cloud model is set up.")
        rest = Reason.FALLBACK if free else Reason.QUOTA if cloud else Reason.LOCAL_FIRST
        return _require(
            [*free, *(Route(model, False, rest) for model in local)],
            "The free cloud quota is used up for now, and no local model is set up.",
            code="model_quota",
        )

    def ask(
        self,
        route: Route,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        """Ask one model. For a cloud model, count the request and remove secrets first."""
        provider = route.provider
        if not route.cloud:
            answer = provider.ask(messages, tools, stop, on_text)
            return replace(answer, origin=provider.label)
        self._count(provider)
        try:
            answer = provider.ask([_cleaned(item) for item in messages], tools, stop, on_text)
        except QuotaError as error:
            self._block(provider, error)
            raise
        return replace(answer, origin=provider.label)

    def usage(self) -> list[Usage]:
        """Today's use of each cloud model."""
        return [self._usage(model) for model in (self._fast, self._strong) if model]

    @property
    def background(self) -> ModelProvider | None:
        """A model for work that nobody waits for, or None if there is no model at all."""
        return _Background(self) if self.has_local or self.has_cloud else None

    def background_routes(self) -> list[Route]:
        """Like `routes`, but at most half of the day's cloud quota, so the chat always has some."""
        found = [
            route
            for route in self.routes(strong=True)
            if not route.cloud or self._has_spare(route.provider)
        ]
        if not found:
            raise PageError(
                "model_quota", "Background work has used its share of today's free cloud quota."
            )
        return [replace(route, reason=Reason.BACKGROUND) for route in found]

    def _has_spare(self, model: ModelProvider) -> bool:
        usage = self._usage(model)
        assumed = ASSUMED_STRONG_LIMIT if model is self._strong else ASSUMED_FAST_LIMIT
        return usage.used < (usage.limit or assumed) // 2

    def _is_blocked(self, model: ModelProvider) -> bool:
        return self._usage(model).blocked_until is not None

    def _usage(self, model: ModelProvider) -> Usage:
        with self._database.read() as connection:
            used = connection.execute(
                "SELECT requests FROM core_usage WHERE model = ? AND day = ?",
                (model.label, self._day()),
            ).fetchone()
            limit = connection.execute(
                "SELECT daily_limit, blocked_until FROM core_limits WHERE model = ?",
                (model.label,),
            ).fetchone()
        until = from_storage(limit["blocked_until"]) if limit else None
        return Usage(
            model.label,
            used["requests"] if used else 0,
            limit["daily_limit"] if limit else None,
            until if until is not None and until > self._clock.now() else None,
        )

    def _count(self, model: ModelProvider) -> None:
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO core_usage (model, day, requests) VALUES (?, ?, 1)"
                " ON CONFLICT (model, day) DO UPDATE SET requests = requests + 1",
                (model.label, self._day()),
            )

    def _block(self, model: ModelProvider, error: QuotaError) -> None:
        now = self._clock.now()
        until = _next_day(now) if error.wait is None else now + error.wait
        with self._database.write() as connection:
            connection.execute(
                "INSERT INTO core_limits (model, daily_limit, blocked_until) VALUES (?, ?, ?)"
                " ON CONFLICT (model) DO UPDATE SET blocked_until = excluded.blocked_until,"
                " daily_limit = coalesce(excluded.daily_limit, daily_limit)",
                (model.label, error.daily_limit, to_storage(until)),
            )

    def _day(self) -> str:
        return to_local(self._clock.now(), QUOTA_ZONE).date().isoformat()


class _Background:
    """The router as an ordinary model, for the modules' own work."""

    def __init__(self, router: Router) -> None:
        self._router = router

    @property
    def label(self) -> str:
        return "background"

    def ask(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        problem: PageError | None = None
        for route in self._router.background_routes():
            try:
                return self._router.ask(route, messages, tools, stop, on_text)
            except PageError as error:
                problem = error
        assert problem is not None  # noqa: S101  # There is always at least one route.
        raise problem


def _require(routes: list[Route], problem: str, code: str = "model_none") -> list[Route]:
    if not routes:
        raise PageError(code, problem)
    return routes


def _next_day(now: datetime) -> datetime:
    tomorrow = to_local(now, QUOTA_ZONE).date() + timedelta(days=1)
    return datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=QUOTA_ZONE)


def _cleaned(message: Message) -> Message:
    calls = tuple(
        replace(call, arguments={k: redact_values(v) for k, v in call.arguments.items()})
        for call in message.calls
    )
    return replace(message, text=redact(message.text), calls=calls)
