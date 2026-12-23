"""The call tools, and the sentences that run them without a model."""

from page.core.phrases import Phrase
from page.core.registry import Access, Registry, Tool
from page.modules.discord.models import CallView, NoInput
from page.modules.discord.service import CallService

_CALL = "(the|this|my) [voice] (call|channel)"


def add_tools(registry: Registry, service: CallService) -> None:
    registry.add_tool(
        Tool(
            "discord_join",
            "Join the Discord voice channel that the owner is in, to talk with them.",
            Access.ADD,
            NoInput,
            service.join,
        )
    )
    registry.add_tool(
        Tool("discord_leave", "Leave the Discord call.", Access.ADD, NoInput, service.leave)
    )
    registry.add_tool(
        Tool(
            "discord_status",
            "Show which Discord voice channel P.A.G.E is in.",
            Access.READ,
            NoInput,
            service.status,
        )
    )
    registry.add_phrase(
        Phrase(
            "discord_join",
            (
                f"[come [and]] join (me|us|{_CALL}) [on discord|in voice]",
                "come (to|into|in) (voice|the call|the voice channel)",
            ),
            _joined,
            "join me",
        )
    )
    registry.add_phrase(
        Phrase(
            "discord_leave",
            (f"leave [me|us|{_CALL}] [now]", "(disconnect|hang up) [now]"),
            _left,
            "leave the call",
        )
    )


def _joined(call: CallView) -> str:
    return f"I'm in {call.channel}. Go ahead, I'm listening."


def _left(_: CallView) -> str:
    return "I left the call."
