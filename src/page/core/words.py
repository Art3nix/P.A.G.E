"""Compares texts by the words they share. No model and no data set, so it costs nothing."""

import re

_WORD = re.compile(r"[^\W_]{3,}")
_COMMON = frozenset(
    re.findall(
        r"\w+",
        """
        about after again also and any are ask been but can could did does for from get give
        had has have her him his how into its just know let like make may more most much need
        new not now one our out please should show some tell than that the their them then
        there these they thing things this today tomorrow use very want was way were what
        when where which who why will with would yes yesterday you your
        """,
    )
)


def stems(text: str) -> set[str]:
    """The words that mean something, cut so that "running" and "runs" have a chance to meet."""
    words = (word.casefold() for word in _WORD.findall(text))
    return {_stem(word) for word in words if word not in _COMMON}


def _stem(word: str) -> str:
    for ending in ("ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            break
    doubled = word[-2:-1] == word[-1:]
    return word[:-1] if doubled or (len(word) > 3 and word[-1] in "ey") else word
