"""The world tools, and the sentences that run them without a model."""

from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.world.models import (
    ChosenFeed,
    ChosenPlace,
    NewFeed,
    NewsList,
    NoInput,
    PlaceSet,
    Weather,
)
from page.modules.world.service import WorldService, describe_day


def add_tools(registry: Registry, service: WorldService) -> None:
    read, add, approve = Access.READ, Access.ADD, Access.NEEDS_APPROVAL
    registry.add_tool(
        Tool(
            "world_weather",
            "The weather now and for three days where the owner is. Use it when plans depend on"
            " it.",
            read,
            NoInput,
            service.weather,
        )
    )
    registry.add_tool(
        Tool(
            "world_weather_elsewhere",
            "The weather in another town.",
            read,
            ChosenPlace,
            service.weather_elsewhere,
        )
    )
    registry.add_tool(
        Tool(
            "world_set_place",
            "Set where the owner is, for the weather.",
            add,
            ChosenPlace,
            service.set_place,
        )
    )
    registry.add_tool(Tool("world_news", "The newest headlines.", read, NoInput, service.news))
    registry.add_tool(Tool("world_feeds", "List the news feeds.", read, NoInput, service.feeds))
    registry.add_tool(
        Tool(
            "world_add_feed",
            "Read headlines from another news feed.",
            approve,
            NewFeed,
            service.add_feed,
            service.describe_add_feed,
        )
    )
    registry.add_tool(
        Tool(
            "world_remove_feed",
            "Stop reading a news feed.",
            approve,
            ChosenFeed,
            service.remove_feed,
            service.describe_remove_feed,
        )
    )
    registry.add_phrase(
        Phrase(
            "world_weather",
            (
                "[(what is|what's|how is|how's|show me)] [the] (weather|forecast) [like] [today]",
                "do I need (a jacket|a coat|an umbrella) [today]",
                "(is it going to|will it) (rain|snow) [today]",
            ),
            _weather,
            "what's the weather",
        )
    )
    registry.add_phrase(
        Phrase(
            "world_weather_elsewhere",
            ("[(what is|what's|how is|how's)] [the] weather [like] in {place}",),
            _weather,
            "weather in Springfield",
            {"place": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "world_set_place",
            ("my place is {place}", "set my (place|location) to {place}"),
            _place,
            "my place is Springfield",
            {"place": Text()},
        )
    )
    registry.add_phrase(
        Phrase(
            "world_news",
            (
                "[show me] [the] (news|headlines)",
                "(what is|what's) (in the news|new in the world|happening in the world)",
            ),
            _news,
            "what's in the news",
        )
    )


def _weather(weather: Weather) -> str:
    start = f"{weather.place}: " if weather.place else "Now "
    return "\n".join(
        [f"{start}{weather.now}.", *weather.warnings, *(describe_day(day) for day in weather.days)]
    )


def _place(result: PlaceSet) -> str:
    return f"Your place is {result.place} now."


def _news(result: NewsList) -> str:
    lines = [f"- {item.title} ({item.source})" for item in result.headlines]
    lines += [f"Could not read {problem}" for problem in result.problems]
    return "\n".join(lines) or "No headlines yet. They are read every half hour."
