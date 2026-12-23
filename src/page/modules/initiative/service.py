"""The logic of speaking first.

Modules notice things: ice on the roads, a finished calculation, a meeting that starts soon. This
module decides whether to say so. It uses plain rules and no model, so it costs nothing and invents
nothing. Whatever is held back during quiet hours is said afterwards, if it is still true then.
"""

from collections.abc import Callable, Iterable
from datetime import datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.ports import Clock, Notifier
from page.core.registry import Signal
from page.modules.initiative.models import BeQuiet, NoInput, Quiet, QuietHours, QuietView

MOST_A_DAY = 10
"""Messages within 24 hours. Urgent ones do not count."""
REMEMBER = timedelta(days=60)


class Told(Protocol):
    """Where it is kept what was said, and when to be quiet."""

    def known(self, keys: Iterable[str]) -> set[str]:
        """Those of the keys that were told already."""
        ...

    def messages_since(self, moment: datetime) -> int:
        """How many messages went out, without urgent ones."""
        ...

    def remember(
        self, signals: Iterable[Signal], now: datetime, forget_before: datetime
    ) -> None: ...

    def quiet(self) -> Quiet: ...

    def set_quiet(self, quiet: Quiet) -> None: ...


class InitiativeService:
    def __init__(
        self,
        told: Told,
        signals: Callable[[], list[Signal]],
        notifier: Notifier,
        clock: Clock,
        zone: ZoneInfo,
    ) -> None:
        self._told = told
        self._signals = signals
        self._notifier = notifier
        self._clock = clock
        self._zone = zone

    def look(self) -> None:
        """The job: say what is new, in one message."""
        noticed = [signal for signal in self._signals() if not signal.silent]
        if not noticed:
            return
        known = self._told.known(signal.key for signal in noticed)
        fresh = {signal.key: signal for signal in noticed if signal.key not in known}
        now = self._clock.now()
        held_back = self._is_quiet(now) or (
            self._told.messages_since(now - timedelta(days=1)) >= MOST_A_DAY
        )
        chosen = [signal for signal in fresh.values() if signal.urgent or not held_back]
        if not chosen:
            return
        text = "\n".join(signal.text for signal in chosen)
        # First the message, then the note. If it stops in between, the key keeps it from doubling.
        key = " ".join(sorted(signal.key for signal in chosen))
        self._notifier.send(text, key, urgent=any(signal.urgent for signal in chosen))
        self._told.remember(chosen, now, now - REMEMBER)

    def be_quiet(self, request: BeQuiet) -> QuietView:
        length = timedelta(minutes=request.minutes or 0, hours=request.hours or 0)
        until = self._clock.now() + length
        self._told.set_quiet(self._told.quiet().model_copy(update={"until": until}))
        return self.status(NoInput())

    def speak_again(self, request: NoInput) -> QuietView:
        """End the quiet that was asked for. The nightly hours stay."""
        self._told.set_quiet(self._told.quiet().model_copy(update={"until": None}))
        return self.status(request)

    def set_hours(self, request: QuietHours) -> QuietView:
        hours = {"from_time": _time(request.start), "to_time": _time(request.end)}
        self._told.set_quiet(self._told.quiet().model_copy(update=hours))
        return self.status(NoInput())

    def status(self, request: NoInput) -> QuietView:
        del request
        now, quiet = self._clock.now(), self._told.quiet()
        asked = quiet.until is not None and quiet.until > now
        return QuietView(
            quiet_now=self._is_quiet(now),
            quiet_until=f"{to_local(quiet.until, self._zone):%a %H:%M}"
            if asked and quiet.until
            else None,
            every_night=f"{quiet.from_time:%H:%M} to {quiet.to_time:%H:%M}"
            if quiet.from_time != quiet.to_time
            else "never",
        )

    def _is_quiet(self, now: datetime) -> bool:
        quiet = self._told.quiet()
        if quiet.until is not None and now < quiet.until:
            return True
        local = to_local(now, self._zone).time()
        start, end = quiet.from_time, quiet.to_time
        if start <= end:
            return start <= local < end
        return local >= start or local < end


def _time(text: str) -> time:
    hour, minute = text.split(":")
    return time(int(hour), int(minute))
