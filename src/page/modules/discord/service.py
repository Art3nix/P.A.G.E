"""Calling the owner, and joining and leaving voice calls. Doing any of it twice is harmless."""

from page.core.errors import PageError
from page.core.ports import Clock, Notifier, VoiceCall
from page.modules.discord.models import Calling, CallView, NoInput


class CallService:
    def __init__(self, call: VoiceCall | None) -> None:
        self._call = call

    def join(self, _: NoInput) -> CallView:
        return CallView(channel=self._connected().join())

    def leave(self, _: NoInput) -> CallView:
        call = self._connected()
        if call.channel() is None:
            raise PageError("not_in_call", "I'm not in a call.")
        call.leave()
        return CallView(channel=None)

    def status(self, _: NoInput) -> CallView:
        return CallView(channel=self._connected().channel())

    def _connected(self) -> VoiceCall:
        if self._call is None:
            raise PageError("only_on_discord", "I can only do that when you ask me on Discord.")
        return self._call


class CallerService:
    """Asks the bot to call. It goes through the outbox, so it also works from the web page."""

    def __init__(self, notifier: Notifier, clock: Clock, *, has_room: bool) -> None:
        self._notifier = notifier
        self._clock = clock
        self._has_room = has_room

    def ring(self, _: NoInput) -> Calling:
        if not self._has_room:
            raise PageError(
                "no_call_room", "I have no call room yet. The runbook says how to set one up."
            )
        # Asking again within the same minute is the same request.
        key = f"call {self._clock.now():%Y-%m-%d %H:%M}"
        self._notifier.send("You asked me to call you.", key, urgent=True)
        return Calling()
