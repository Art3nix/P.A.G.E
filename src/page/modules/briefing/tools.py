"""The briefing tools, and the sentences that run them without a model."""

from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.briefing.models import NoInput, Plan, PlanBriefing
from page.modules.briefing.service import BriefingService, as_text


def add_tools(registry: Registry, service: BriefingService) -> None:
    # Private, because it holds whatever the other modules know, such as appointments.
    registry.add_tool(
        Tool(
            "briefing_now",
            "Everything that is on today: what to do, appointments and more. Use it when the owner"
            " asks what to do or how the day looks, then suggest what to start with and why.",
            Access.READ,
            NoInput,
            service.now,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "briefing_plan",
            "Send the briefing every day at a time. Replaces the time that was set before.",
            Access.ADD,
            PlanBriefing,
            service.plan,
        )
    )
    registry.add_tool(
        Tool("briefing_stop", "Stop the daily briefing.", Access.ADD, NoInput, service.stop)
    )
    registry.add_phrase(
        Phrase(
            "briefing_now",
            (
                "what should I do [today|now|next]",
                "(brief me|good morning|my briefing|give me (my|a|the) briefing)",
                "(what is|what's) (on|up|planned) [for] today",
                "how does my day look",
            ),
            as_text,
            "what should I do today",
        )
    )
    registry.add_phrase(
        Phrase(
            "briefing_plan",
            ("brief me (every day|daily|every morning) at {at}",),
            _planned,
            "brief me every day at 7:30",
            {"at": Text(form=r"\d{1,2}:\d{2}")},
        )
    )
    registry.add_phrase(
        Phrase("briefing_stop", ("stop the daily briefing",), _planned, "stop the daily briefing")
    )


def _planned(plan: Plan) -> str:
    if plan.daily_at_local_time is None:
        return "There is no daily briefing any longer."
    return f"I will brief you every day at {plan.daily_at_local_time}."
