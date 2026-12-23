"""Removes passwords and keys from text before it goes to a cloud model.

It knows common shapes only. It is a safety net, not a reason to send secrets.
"""

import re
from typing import cast

REMOVED = "[removed]"

_SHAPES = [
    re.compile(pattern, re.DOTALL)
    for pattern in (
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
        r"\bAIza[\w-]{30,}",
        r"\b(?:sk|rk|pk)[-_](?:[A-Za-z]+[-_])*[\w-]{16,}",
        r"\bgh[pousr]_\w{20,}",
        r"\bgithub_pat_\w{20,}",
        r"\bglpat-[\w-]{16,}",
        r"\bxox[a-z]-[\w-]{10,}",
        r"\bya29\.[\w-]{20,}",
        r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
        # JSON web tokens.
        r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*",
        # Discord bot tokens.
        r"\b[MNO][\w-]{23,27}\.[\w-]{6}\.[\w-]{27,}",
    )
]
_VALUE = r"(?:\"[^\"]+\"|'[^']+'|[^\s,;}\"']+)"
_NAMES = r"\b(?:password|passwd|passphrase|passcode|pwd)\b"
_KEY_NAMES = r"\b(?:secret|api[ _-]?key|access[ _-]?token|auth[ _-]?token|token)\b"
_AFTER_NAME = [
    # "is" only after words that mean nothing else: "the secret is patience" is not a secret.
    re.compile(rf"(?i)({_NAMES}[\"']?\s*(?:[:=]|\bis\b)\s*){_VALUE}"),
    re.compile(rf"(?i)({_KEY_NAMES}[\"']?\s*[:=]\s*){_VALUE}"),
    re.compile(r"(?i)(\bauthorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic)\s+)[^\s\"']+"),
    re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]{20,}"),
]
_IN_ADDRESS = re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^\s/@]+@")


def redact(text: str) -> str:
    """Replace everything that looks like a secret."""
    for shape in _SHAPES:
        text = shape.sub(REMOVED, text)
    for name in _AFTER_NAME:
        text = name.sub(rf"\1{REMOVED}", text)
    return _IN_ADDRESS.sub(rf"\1{REMOVED}@", text)


def redact_values(value: object) -> object:
    """Do the same inside the arguments of a tool call."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [redact_values(item) for item in cast(list[object], value)]
    if isinstance(value, dict):
        items = cast(dict[str, object], value).items()
        return {name: redact_values(item) for name, item in items}
    return value
