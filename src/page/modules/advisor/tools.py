"""The advisor tools, all private, and the sentences that run them without a model."""

from page.core.phrases import Phrase
from page.core.registry import Access, Registry, Tool
from page.modules.advisor.models import Forget, MemoryList, NoInput, Remember, Talk
from page.modules.advisor.service import AdvisorService


def add_tools(registry: Registry, service: AdvisorService) -> None:
    registry.add_tool(
        Tool(
            "advisor_start",
            "Open a conversation with the life advisor. Use it when the owner wants advice about"
            " their life, or wants to talk about something personal.",
            Access.ADD,
            NoInput,
            service.start,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "advisor_end",
            "End the conversation with the life advisor.",
            Access.ADD,
            NoInput,
            service.end,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "advisor_memory",
            "List what the advisor remembers about the owner.",
            Access.READ,
            NoInput,
            service.memory,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "advisor_remember",
            "Remember a goal, a value or a fact about the owner for later conversations.",
            Access.NEEDS_APPROVAL,
            Remember,
            service.remember,
            service.describe_remember,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "advisor_forget",
            "Forget one thing that the advisor remembers.",
            Access.NEEDS_APPROVAL,
            Forget,
            service.forget,
            service.describe_forget,
            private=True,
        )
    )
    _add_phrases(registry)


def _add_phrases(registry: Registry) -> None:
    registry.add_phrase(
        Phrase(
            "advisor_start",
            (
                "I (need|want|would like) [some] (advice|life advice)",
                "[I want to|let me] talk to my [life] advisor",
            ),
            _started,
            "I need some advice",
        )
    )
    registry.add_phrase(
        Phrase(
            "advisor_end",
            ("(end|stop|leave) (the advisor|the advice|[the] talk with my [life] advisor)",),
            _ended,
            "end the talk with my advisor",
        )
    )
    registry.add_phrase(
        Phrase(
            "advisor_memory",
            ("what does my [life] advisor (know|remember) [about me]",),
            _known,
            "what does my advisor know about me",
        )
    )


def _started(_: Talk) -> str:
    return (
        "I am listening. What is on your mind?\n"
        "This talk stays on your own hardware until you say “end the talk with my advisor”. "
        "I am a program, not a professional."
    )


def _ended(_: Talk) -> str:
    return "The talk with your advisor is over."


def _known(found: MemoryList) -> str:
    return (
        "\n".join(f"{item.id}. {item.kind.value}: {item.text}" for item in found.memories)
        or "Nothing yet. It asks before it remembers something."
    )
