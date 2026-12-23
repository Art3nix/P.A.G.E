"""The discord module: asking P.A.G.E to join or leave a voice call.

The connection itself is in `page/adapters/discord`, and runs only while this module is on.
"""

from page.core.ports import VoiceCall
from page.core.registry import Registry
from page.modules.discord.service import CallService
from page.modules.discord.tools import add_tools


def register(registry: Registry, call: VoiceCall | None = None) -> None:
    """`call` is there only in the bot's own process, `page discord`."""
    registry.set_topic(
        "join or leave a Discord voice call", "discord call voice join leave talk channel"
    )
    add_tools(registry, CallService(call))
