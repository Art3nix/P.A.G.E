"""Weather from Open-Meteo, which needs no account, and headlines from news feeds."""

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlencode, urljoin
from xml.etree.ElementTree import Element, ParseError, fromstring
from xml.parsers.expat import ExpatError, ParserCreate

from pydantic import BaseModel, ValidationError

from page.adapters.internet.fetch import Fetcher
from page.core.errors import PageError
from page.core.ports import FoundPlace, Headline, WeatherHour

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
PLACES_URL = "https://geocoding-api.open-meteo.com/v1/search"
MOST_HEADLINES = 20
_LONGEST_TITLE = 200
_TAG = re.compile(r"<[^>]{0,500}>")


class _Place(BaseModel):
    name: str
    latitude: float
    longitude: float
    country: str = ""
    admin1: str = ""


class _Places(BaseModel):
    results: list[_Place] = []


class _Hours(BaseModel):
    time: list[int]
    temperature_2m: list[float | None]
    precipitation: list[float | None]
    wind_gusts_10m: list[float | None]
    weather_code: list[int | None]


class _Forecast(BaseModel):
    hourly: _Hours


class OnlineWorld:
    def __init__(
        self,
        fetcher: Fetcher | None = None,
        forecast_url: str = FORECAST_URL,
        places_url: str = PLACES_URL,
    ) -> None:
        self._fetcher = fetcher or Fetcher()
        self._forecast_url = forecast_url
        self._places_url = places_url

    def find_place(self, name: str) -> Sequence[FoundPlace]:
        question = urlencode({"name": name, "count": 5, "language": "en"})
        found = self._ask(f"{self._places_url}?{question}", _Places)
        return [
            FoundPlace(
                ", ".join(dict.fromkeys(filter(None, (item.name, item.admin1, item.country)))),
                item.latitude,
                item.longitude,
            )
            for item in found.results
        ]

    def weather(self, latitude: float, longitude: float) -> Sequence[WeatherHour]:
        question = urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "hourly": "temperature_2m,precipitation,wind_gusts_10m,weather_code",
                "timeformat": "unixtime",
                "timezone": "GMT",
                "past_days": 1,
                "forecast_days": 4,
            }
        )
        hours = self._ask(f"{self._forecast_url}?{question}", _Forecast).hourly
        try:
            rows = list(
                zip(
                    hours.time,
                    hours.temperature_2m,
                    hours.precipitation,
                    hours.wind_gusts_10m,
                    hours.weather_code,
                    strict=True,
                )
            )
        except ValueError:
            raise _unexpected() from None
        return [
            WeatherHour(datetime.fromtimestamp(at, UTC), warmth, rain or 0, gusts or 0, code)
            for at, warmth, rain, gusts, code in rows
            if warmth is not None and code is not None
        ]

    def headlines(self, url: str) -> Sequence[Headline]:
        answer = self._fetcher.get(url)
        root = _parsed(answer.body)
        found: list[Headline] = []
        for item in root.iter():
            if _name(item) not in {"item", "entry"}:
                continue
            title = _plain(_text(item, "title"))
            if title:
                link = urljoin(answer.url, _link(item))
                found.append(Headline(title, link if _is_web(link) else "", _published(item)))
            if len(found) == MOST_HEADLINES:
                break
        if not found:
            raise PageError("feed_empty", "There are no headlines at this address.")
        return found

    def _ask[Shape: BaseModel](self, url: str, shape: type[Shape]) -> Shape:
        try:
            return shape.model_validate_json(self._fetcher.get(url).body)
        except ValidationError:
            raise _unexpected() from None


def _parsed(body: bytes) -> Element:
    checker = ParserCreate()
    checker.StartDoctypeDeclHandler = _refuse
    try:
        # A document type can make a small file grow without end, and no honest feed needs one.
        checker.Parse(body, True)
        return fromstring(body)  # noqa: S314 - checked above
    except (ExpatError, ParseError, LookupError, ValueError):
        raise PageError("feed_invalid", "This address is not a news feed.") from None


def _refuse(*_: object) -> None:
    raise ValueError


def _name(item: Element) -> str:
    """The name without its namespace, because RSS and Atom use different ones."""
    return item.tag.rpartition("}")[2]


def _text(item: Element, name: str) -> str:
    return next(("".join(part.itertext()) for part in item if _name(part) == name), "")


def _link(item: Element) -> str:
    """RSS writes the address between the tags, Atom as an attribute."""
    links = [part for part in item if _name(part) == "link"]
    for part in links:
        if part.get("href") and part.get("rel", "alternate") == "alternate":
            return part.get("href", "")
    return next((part.text.strip() for part in links if part.text), "")


def _published(item: Element) -> datetime | None:
    text = next(
        filter(None, (_text(item, name) for name in ("pubDate", "published", "updated"))), ""
    )
    for read in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            moment = read(text.strip())
        except ValueError:
            continue
        return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC)
    return None


def _plain(text: str) -> str:
    return " ".join(unescape(_TAG.sub("", text)).split())[:_LONGEST_TITLE]


def _is_web(link: str) -> bool:
    return link.startswith(("https://", "http://"))


def _unexpected() -> PageError:
    return PageError("weather_unexpected", "The weather service sent something unexpected.")
