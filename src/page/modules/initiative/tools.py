"""The tools for when P.A.G.E may speak first, and their sentences."""

from page.core.phrases import Number, Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.initiative.models import BeQuiet, NoInput, QuietHours, QuietView
from page.modules.initiative.service import InitiativeService

_CLOCK_TIME = Text(form=r"\d{1,2}:\d{2}")


def add_tools(registry: Registry, service: InitiativeService) -> None:
    registry.add_tool(
        Tool(
            "initiative_quiet",
            "Do not speak first for a while. Reminders and urgent things still come.",
            Access.ADD,
            BeQuiet,
            service.be_quiet,
        )
    )
    registry.add_tool(
        Tool(
            "initiative_resume",
            "End the quiet that the owner asked for.",
            Access.ADD,
            NoInput,
            service.speak_again,
        )
    )
    registry.add_tool(
        Tool(
            "initiative_hours",
            "Set the hours of the night in which P.A.G.E does not speak first.",
            Access.ADD,
            QuietHours,
            service.set_hours,
        )
    )
    registry.add_tool(
        Tool(
            "initiative_status",
            "Show when P.A.G.E is quiet.",
            Access.READ,
            NoInput,
            service.status,
        )
    )
    registry.add_phrase(
        Phrase(
            "initiative_quiet",
            (
                "(leave me alone|do not disturb|be quiet|quiet) for {minutes} (minute|minutes)",
                "(leave me alone|do not disturb|be quiet|quiet) for {hours} (hour|hours)",
            ),
            _view,
            "leave me alone for 2 hours",
            {"minutes": Number(0, 100_000), "hours": Number(0, 1000)},
        )
    )
    registry.add_phrase(
        Phrase(
            "initiative_resume",
            ("you (can|may) (talk|speak) again", "I am back", "I'm back"),
            _view,
            "you can talk again",
        )
    )
    registry.add_phrase(
        Phrase(
            "initiative_hours",
            ("(be quiet|quiet hours) from {start} to {end}",),
            _view,
            "quiet hours from 22:00 to 7:30",
            {"start": _CLOCK_TIME, "end": _CLOCK_TIME},
        )
    )
    registry.add_phrase(
        Phrase(
            "initiative_status",
            ("when are you quiet", "[show] quiet hours"),
            _view,
            "when are you quiet",
        )
    )


def _view(view: QuietView) -> str:
    if view.quiet_until is not None:
        return f"I will not speak first until {view.quiet_until}, unless it is urgent."
    return f"I speak up when something matters. Quiet hours: {view.every_night}."
