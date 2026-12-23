"""Fitting text to Discord."""

import re

LONGEST_MESSAGE = 1900
"""Discord allows 2000 characters. The rest is room for formatting."""
_FORMATTING = re.compile(r"([\\*_~`|>#\[\]()<:@-])")


def literally(text: str) -> str:
    """Switch off Discord's formatting, which could hide words or disguise a link."""
    return _FORMATTING.sub(r"\\\1", text)
