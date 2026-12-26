"""Writing times, dates and units the way that a person says them.

The voice reads "22:00" as digits and "mm" as letters, so both become words before it gets them.
"""

import re
from calendar import day_abbr, day_name, month_abbr, month_name
from collections.abc import Callable

_UNITS = {
    "mm": ("millimeter", "millimeters"),
    "cm": ("centimeter", "centimeters"),
    "m": ("meter", "meters"),
    "km": ("kilometer", "kilometers"),
    "km/h": ("kilometer per hour", "kilometers per hour"),
    "kph": ("kilometer per hour", "kilometers per hour"),
    "m/s": ("meter per second", "meters per second"),
    "°C": ("degree Celsius", "degrees Celsius"),
    "°F": ("degree Fahrenheit", "degrees Fahrenheit"),
    "°": ("degree", "degrees"),
    "%": ("percent", "percent"),
    "g": ("gram", "grams"),
    "kg": ("kilogram", "kilograms"),
    "ml": ("milliliter", "milliliters"),
    "l": ("liter", "liters"),
    "ms": ("millisecond", "milliseconds"),
    "s": ("second", "seconds"),
    "sec": ("second", "seconds"),
    "min": ("minute", "minutes"),
    "mins": ("minute", "minutes"),
    "h": ("hour", "hours"),
    "hr": ("hour", "hours"),
    "hrs": ("hour", "hours"),
    "W": ("watt", "watts"),
    "kWh": ("kilowatt hour", "kilowatt hours"),
    "hPa": ("hectopascal", "hectopascals"),
    "kB": ("kilobyte", "kilobytes"),
    "MB": ("megabyte", "megabytes"),
    "GB": ("gigabyte", "gigabytes"),
    "TB": ("terabyte", "terabytes"),
    "€": ("euro", "euros"),
    "EUR": ("euro", "euros"),
    "$": ("dollar", "dollars"),
    "USD": ("dollar", "dollars"),
    "£": ("pound", "pounds"),
    "GBP": ("pound", "pounds"),
}
_NUMBER = r"\d+(?:[.,]\d+)*"
_ANY_UNIT = "|".join(re.escape(unit) for unit in sorted(_UNITS, key=len, reverse=True))
_MEASURE = re.compile(rf"(?<![\w.,])({_NUMBER})\s?({_ANY_UNIT})(?![\w/°²³])")
_REPEATED_UNIT = re.compile(
    rf"({_NUMBER})\s?({_ANY_UNIT})(\s?[-\u2013\u2014]\s?|\s(?:and|to|or)\s)"
    rf"(?=[-\u2212]?{_NUMBER}\s?\2(?![\w/]))"
)
"""The first unit in "3 °C to 9 °C", which nobody says twice."""
_PRICE = re.compile(rf"([€$£])\s?({_NUMBER})(?![\w%])")

_TIME = r"(?:[01]?\d|2[0-3]):[0-5]\d"
_HALF = r"(?:\s?([ap])\.?m\b\.?)"
_CLOCK = re.compile(rf"(?<![\d:.,])({_TIME})(?::[0-5]\d(?:\.\d+)?)?(?!:?\d){_HALF}?", re.I)
_HOUR_ONLY = re.compile(rf"(?<![\d:.,])(\d{{1,2}}){_HALF}", re.I)
_RANGE = re.compile(
    # Times on both sides, or numbers on both sides that are not a part of something longer.
    rf"(?<![\d:.,-])({_TIME}(?:\s?[ap]\.?m\.?)?)\s?[-\u2013\u2014]\s?(?={_TIME})|"
    rf"(?<![\w:.,/+-])({_NUMBER})(?:\u2013|\s?-(?=\d+(?:[.,]\d+)?\s?(?:{_ANY_UNIT})(?!\w)))"
    r"(?=[-\u2212]?\d)",
    re.I,
)
_MINUS = re.compile(r"(?<![\w)-])[-\u2212](?=\d)")

_WEEKDAYS = {day_abbr[number]: day_name[number] for number in range(7)}
_MONTHS = {month_abbr[number]: number for number in range(1, 13)}
_DAY = r"(?:0?[1-9]|[12]\d|3[01])"
_WEEKDAY = re.compile(rf"\b({'|'.join(_WEEKDAYS)})\b\.?(?=,?\s+(?:\d|(?:{'|'.join(_MONTHS)})\b))")
_ISO_DATE = re.compile(
    rf"(?P<weekday>(?:{'|'.join(day_name)}),?\s+\(?)?"
    rf"(?<![\w-])(?P<year>\d{{4}})-(?P<month>0[1-9]|1[0-2])-(?P<day>{_DAY})(?![\d-])"
    r"(?:T(?=\d\d:))?"
)
_SHORT_MONTH = re.compile(
    rf"\b(?P<first>{_DAY})\.?\s(?P<month>{'|'.join(_MONTHS)})\b\.?|"
    rf"\b(?P<month2>{'|'.join(_MONTHS)})\.?\s(?P<second>{_DAY})\b(?![:.\d])"
)
_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\be\.g\.,?", re.I), "for example"),
    (re.compile(r"\bi\.e\.,?", re.I), "that is"),
    (re.compile(r"\betc\."), "and so on"),
    (re.compile(r"\bapprox\."), "about"),
    (re.compile(r"\bvs\.?(?=\s)"), "versus"),
    (re.compile(r"[~≈]\s?(?=\d)"), "about "),
    (re.compile(r"\s*(?:->|→)\s*"), " to "),
    (re.compile(r"\s&\s"), " and "),
)
_PICTURES = re.compile("[\u2600-\u27bf\u2b00-\u2bff\U0001f000-\U0001faff\ufe0f\u200d]")


def said_aloud(text: str) -> str:
    """The same text with times, dates, units and abbreviations as words. Twice changes nothing."""
    text = _PICTURES.sub("", text)
    for pattern, words in _WORDS:
        text = pattern.sub(words, text)
    text = _WEEKDAY.sub(lambda match: _WEEKDAYS[match[1]], text)
    text = _ISO_DATE.sub(_date, text)
    text = _SHORT_MONTH.sub(_short_date, text)
    text = _RANGE.sub(lambda match: f"{match[1] or match[2]} to ", text)
    text = _CLOCK.sub(_ending_kept(_time), text)
    text = _HOUR_ONLY.sub(_ending_kept(lambda match: f"{match[1]} {match[2].upper()}M"), text)
    text = _PRICE.sub(lambda match: _amount(match[2], match[1]), text)
    text = _REPEATED_UNIT.sub(_first_of_two, text)
    text = _MEASURE.sub(lambda match: _amount(match[1], match[2]), text)
    return _MINUS.sub("minus ", text)


def _ending_kept(say: Callable[[re.Match[str]], str]) -> Callable[[re.Match[str]], str]:
    """Keep the full stop of a sentence that ends with "p.m."."""

    def words(match: re.Match[str]) -> str:
        after = match.string[match.end() :].lstrip()
        ends = match[0].endswith(".") and (not after or after[0].isupper())
        return say(match) + "." * ends

    return words


def _time(match: re.Match[str]) -> str:
    """`17:05` becomes "5 oh 5 PM"."""
    hour, minute = map(int, match[1].split(":"))
    half = f"{match[2].upper()}M" if match[2] else ("PM" if hour >= 12 else "AM")
    if not minute and not match[2] and hour in {0, 12}:
        return "noon" if hour else "midnight"
    minutes = f" oh {minute}" if 0 < minute < 10 else f" {minute}" if minute else ""
    return f"{hour % 12 or 12}{minutes} {half}"


def _date(match: re.Match[str]) -> str:
    """With the day of the week in front, a date is close, so the year is left out."""
    date = f"{month_name[int(match['month'])]} {_ordinal(int(match['day']))}"
    if match["weekday"] is None:
        date += f", {match['year']}"
    space = " " if match[0].endswith("T") else ""
    return f"{match['weekday'] or ''}{date}{space}"


def _short_date(match: re.Match[str]) -> str:
    month = _MONTHS[match["month"] or match["month2"]]
    return f"{month_name[month]} {_ordinal(int(match['first'] or match['second']))}"


def _ordinal(day: int) -> str:
    ending = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{ending}"


def _amount(number: str, unit: str) -> str:
    return f"{number} {_UNITS[unit][number != '1']}"


def _first_of_two(match: re.Match[str]) -> str:
    joint = match[3] if match[3].strip().isalpha() else " to "
    return f"{match[1]}{joint}"
