"""Joining and leaving voice calls. Doing either twice is harmless."""

from page.core.errors import PageError
from page.core.ports import VoiceCall
from page.modules.discord.models import CallView, NoInput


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
