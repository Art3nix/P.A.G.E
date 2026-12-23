"""The laptop tools, and the sentences that run them without a model."""

from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.laptop.models import (
    LaptopDone,
    LaptopStatus,
    LookAtScreen,
    NoInput,
    RunOnLaptop,
    ScreenSeen,
)
from page.modules.laptop.service import LaptopService


def add_tools(registry: Registry, service: LaptopService) -> None:
    registry.add_tool(
        Tool(
            "laptop_status",
            "Whether the owner's laptop is connected, how it is, and which actions it can run.",
            Access.READ,
            NoInput,
            service.status,
        )
    )
    registry.add_tool(
        Tool(
            "laptop_run",
            "Do something on the owner's laptop, by its name in laptop_status. Only when the owner"
            " asks.",
            Access.ADD,
            RunOnLaptop,
            service.run,
            slow=True,
        )
    )
    registry.add_tool(
        Tool(
            "laptop_run_with_approval",
            "The same for an action that needs approval.",
            Access.NEEDS_APPROVAL,
            RunOnLaptop,
            service.run_approved,
            service.describe,
            slow=True,
        )
    )
    registry.add_tool(
        Tool(
            "laptop_look",
            "Look at the laptop's screen and answer a question about it. Only when the owner asks"
            " about the screen.",
            Access.READ,
            LookAtScreen,
            service.look,
            private=True,
            slow=True,
        )
    )
    registry.add_phrase(
        Phrase(
            "laptop_status",
            (
                "[my] laptop status",
                "is my laptop (connected|there|on)",
            ),
            _status,
            "laptop status",
        )
    )
    registry.add_phrase(
        Phrase(
            "laptop_look",
            (
                "(what is|what's) on my screen",
                "what (am I|are we) looking at",
                "look at my screen",
                "look at my screen (and|to) {question}",
            ),
            _seen,
            "what's on my screen",
            {"question": Text()},
        )
    )
    registry.add_shortcuts(service.shortcuts, _done)


def _done(result: LaptopDone) -> str:
    return result.text


def _seen(result: ScreenSeen) -> str:
    return result.text


def _status(found: LaptopStatus) -> str:
    lines = ["Your laptop is connected." if found.connected else "Your laptop is not connected."]
    if found.problem:
        lines.append(found.problem)
    if not found.connected:
        return "\n".join(lines)
    lines += found.status
    lines += [
        f"- {action.name}{' (asks you first)' if action.needs_approval else ''}"
        for action in found.actions
    ]
    return "\n".join(lines)
