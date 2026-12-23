"""The logic of the world module: the weather and the headlines.

A job copies both into P.A.G.E's own tables every half hour, so an answer is quick and still works
when a service is down. Warnings follow from plain rules, not from a model.
"""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from page.core.clock import to_local
from page.core.errors import PageError
from page.core.ports import Clock, FoundPlace, Headline, WeatherHour, WorldSource
from page.core.registry import Row, Signal, Tile
from page.modules.world.models import (
    ChosenFeed,
    ChosenPlace,
    DayWeather,
    Feed,
    FeedList,
    NewFeed,
    News,
    NewsList,
    NoInput,
    PlaceSet,
    Weather,
)

UPDATE_EVERY = timedelta(minutes=30)
MOST_FEEDS = 12
MOST_NEWS = 12
STRONG_GUSTS = 75
"""In km/h. From about here, branches break."""
WARN_AHEAD = timedelta(hours=18)
_SHOWN_HEADLINES = 5
_FREEZING = {48, 56, 57, 66, 67}
_THUNDER = {95, 96, 97, 99}
# The codes of the World Meteorological Organization that the weather service uses.
_SKY = {
    0: "clear",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "freezing fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light showers",
    81: "showers",
    82: "violent showers",
    85: "snow showers",
    86: "heavy snow showers",
    95: "thunderstorms",
    96: "thunderstorms with hail",
    97: "heavy thunderstorms",
    99: "thunderstorms with heavy hail",
}


class World(Protocol):
    """Where the copy of the weather and the news is kept."""

    def place(self) -> FoundPlace | None: ...

    def set_place(self, place: FoundPlace, hours: Sequence[WeatherHour]) -> None: ...

    def hours(self) -> list[WeatherHour]: ...

    def replace_hours(self, hours: Sequence[WeatherHour]) -> None: ...

    def feeds(self) -> list[Feed]: ...

    def add_feed(self, url: str, name: str) -> Feed: ...

    def remove_feed(self, name: str) -> None: ...

    def replace_headlines(self, feed_id: int, headlines: Sequence[Headline]) -> None: ...

    def set_problem(self, feed_id: int, problem: str) -> None: ...

    def headlines(self) -> list[tuple[str, Headline]]:
        """Every headline with the name of its feed, in the order of the feed."""
        ...


class WorldService:
    def __init__(self, source: WorldSource, world: World, clock: Clock, zone: ZoneInfo) -> None:
        self._source = source
        self._world = world
        self._clock = clock
        self._zone = zone

    def update(self) -> None:
        """The job. One source that fails does not hold up the others."""
        place = self._world.place()
        failure: PageError | None = None
        if place is not None:
            try:
                hours = self._source.weather(place.latitude, place.longitude)
                self._world.replace_hours(hours)
            except PageError as error:
                failure = error
        for feed in self._world.feeds():
            self._read(feed)
        if failure is not None:
            raise failure

    def set_place(self, request: ChosenPlace) -> PlaceSet:
        place = self._find(request.place)
        self._world.set_place(place, self._source.weather(place.latitude, place.longitude))
        return PlaceSet(place=place.name)

    def weather(self, request: NoInput) -> Weather:
        del request
        if self._world.place() is None:
            raise PageError(
                "world_no_place", 'Say where you are first, such as "my place is Springfield".'
            )
        return self._describe(self._world.hours())

    def weather_elsewhere(self, request: ChosenPlace) -> Weather:
        place = self._find(request.place)
        weather = self._describe(self._source.weather(place.latitude, place.longitude))
        return weather.model_copy(update={"place": place.name})

    def news(self, request: NoInput) -> NewsList:
        """The newest headlines, taking turns between the sources."""
        del request
        by_feed: dict[str, list[Headline]] = {}
        for name, headline in self._world.headlines():
            by_feed.setdefault(name, []).append(headline)
        longest = max(map(len, by_feed.values()), default=0)
        mixed = [
            (name, items[place])
            for place in range(longest)
            for name, items in by_feed.items()
            if place < len(items)
        ]
        return NewsList(
            headlines=[
                News(title=item.title, source=name, link=item.link, when=self._age(item))
                for name, item in mixed[:MOST_NEWS]
            ],
            problems=[
                f"{feed.name}: {feed.problem}" for feed in self._world.feeds() if feed.problem
            ],
        )

    def feeds(self, request: NoInput) -> FeedList:
        del request
        return FeedList(feeds=self._world.feeds())

    def add_feed(self, request: NewFeed) -> Feed:
        known = self._world.feeds()
        if all(feed.url != request.url for feed in known):
            if len(known) >= MOST_FEEDS:
                raise PageError("world_feeds_full", f"There are {MOST_FEEDS} feeds already.")
            if any(feed.name.casefold() == request.name.casefold() for feed in known):
                raise PageError("world_feed_exists", f"There is a feed called {request.name}.")
        headlines = self._source.headlines(request.url)
        feed = self._world.add_feed(request.url, request.name)
        self._world.replace_headlines(feed.id, headlines)
        return feed

    def describe_add_feed(self, request: NewFeed) -> str:
        return f"Read headlines from {request.url} every half hour, as “{request.name}”."

    def remove_feed(self, request: ChosenFeed) -> FeedList:
        """Removing a feed that is gone already is fine."""
        self._world.remove_feed(request.name)
        return self.feeds(NoInput())

    def describe_remove_feed(self, request: ChosenFeed) -> str:
        return f"Stop reading headlines from “{request.name}”."

    def weather_lines(self) -> list[str]:
        """For the briefing."""
        if self._world.place() is None:
            return []
        weather = self._describe(self._world.hours())
        today = [describe_day(weather.days[0])] if weather.days else []
        return [f"Now {weather.now}", *today, *weather.warnings]

    def news_lines(self) -> list[str]:
        """For the briefing."""
        found = self.news(NoInput()).headlines[:3]
        return [f"{item.title} ({item.source})" for item in found]

    def signals(self) -> list[Signal]:
        """Weather that the owner should know about before going out."""
        return [
            Signal(f"{kind}-{day.isoformat()}", text, event="weather")
            for kind, day, text in self._warnings()
        ]

    def tile(self) -> Tile:
        rows: list[Row] = []
        try:
            weather = self.weather(NoInput())
        except PageError as error:
            rows.append(Row(error.message))
        else:
            if weather.days:
                today = weather.days[0]
                now, _, sky = weather.now.partition(", ")
                detail = f"{today.lowest} to {today.highest} °C today, {today.rain_mm:g} mm of rain"
                place = self._world.place()
                spot = (place.latitude, place.longitude) if place else None
                rows.append(Row(sky.capitalize(), detail, now, spot=spot))
            rows += [Row(text, urgent=True) for text in weather.warnings]
        rows += [
            Row(item.title, item.source, item.when)
            for item in self.news(NoInput()).headlines[:_SHOWN_HEADLINES]
        ]
        return Tile("World", rows)

    def _find(self, name: str) -> FoundPlace:
        found = self._source.find_place(name)
        if not found and "," in name:
            # The service knows "Springfield", but not "Springfield, Ohio".
            start, _, rest = name.partition(",")
            wanted = rest.strip().casefold()
            similar = self._source.find_place(start.strip())
            found = [place for place in similar if wanted in place.name.casefold()]
        if not found:
            raise PageError("world_no_such_place", f"The weather service does not know {name}.")
        return found[0]

    def _read(self, feed: Feed) -> None:
        try:
            self._world.replace_headlines(feed.id, self._source.headlines(feed.url))
        except PageError as error:
            self._world.set_problem(feed.id, error.message)

    def _describe(self, hours: Sequence[WeatherHour]) -> Weather:
        now = self._clock.now()
        current = next((hour for hour in hours if hour.at <= now < hour.at + _HOUR), None)
        if current is None:
            raise PageError("world_no_weather", "There is no recent forecast. Try again later.")
        today = to_local(now, self._zone).date()
        days = [self._day(day, hours) for day in (today + timedelta(days=n) for n in range(3))]
        return Weather(
            now=f"{round(current.temperature)} °C, {_sky(current.code)}",
            days=[day for day in days if day is not None],
            warnings=[text for _, _, text in self._warnings(hours)],
        )

    def _day(self, day: date, hours: Sequence[WeatherHour]) -> DayWeather | None:
        own = [hour for hour in hours if to_local(hour.at, self._zone).date() == day]
        if len(own) < 12:
            return None  # Too little of it to speak of a highest temperature.
        # Of the hours when somebody looks at the sky, the worst is what the owner needs to know.
        awake = [hour for hour in own if 7 <= to_local(hour.at, self._zone).hour <= 22]
        return DayWeather(
            day=f"{day:%A}",
            sky=_sky(max(hour.code for hour in awake or own)),
            lowest=round(min(hour.temperature for hour in own)),
            highest=round(max(hour.temperature for hour in own)),
            rain_mm=round(sum(hour.rain for hour in own), 1),
            strongest_gusts_kmh=round(max(hour.gusts for hour in own)),
        )

    def _warnings(self, hours: Sequence[WeatherHour] | None = None) -> list[tuple[str, date, str]]:
        """What kind of danger, on which day, and what to tell the owner."""
        now = self._clock.now()
        soon = [
            hour
            for hour in (self._world.hours() if hours is None else hours)
            if now - _HOUR < hour.at <= now + WARN_AHEAD
        ]
        found: list[tuple[str, date, str]] = []
        checks = (
            ("ice", [hour for hour in soon if hour.code in _FREEZING], "Ice is likely"),
            ("gusts", [hour for hour in soon if hour.gusts >= STRONG_GUSTS], "Storm gusts are due"),
            ("thunder", [hour for hour in soon if hour.code in _THUNDER], "Thunderstorms are due"),
        )
        for kind, fitting, text in checks:
            if not fitting:
                continue
            first = fitting[0]
            at = to_local(first.at, self._zone)
            when = "now" if first.at <= now else f"from about {at:%H:%M}"
            found.append((kind, at.date(), f"{text} {when}."))
        return found

    def _age(self, headline: Headline) -> str:
        if headline.published_at is None:
            return ""
        hours = int((self._clock.now() - headline.published_at) / _HOUR)
        if hours < 1:
            return "now"
        return f"{hours} h" if hours < 48 else f"{hours // 24} d"


_HOUR = timedelta(hours=1)


def describe_day(day: DayWeather) -> str:
    """One day in one line."""
    rain = f", {day.rain_mm:g} mm of rain" if day.rain_mm else ""
    return f"{day.day}: {day.sky}, {day.lowest} to {day.highest} °C{rain}"


def _sky(code: int) -> str:
    return _SKY.get(code, "unsettled")
