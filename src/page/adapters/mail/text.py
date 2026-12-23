"""Turns a raw mail into the few words that matter.

Mails come from anybody, so whatever is wrong with one must not stop the rest.
"""

import re
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses
from urllib.parse import urlsplit

from page.adapters.internet.web import page_text

LONGEST_BEGINNING = 300
_LONGEST_HEADER = 200
_LONGEST_LINK = 40
_ADDRESS = re.compile(r"[^\s@<>\",;:]+@[^\s@<>\",;:]+")
_LINK = re.compile(r"https?://\S+")
_QUOTE_STARTS = re.compile(
    r"^(-{2,} ?(original message|forwarded message).*|on .{5,200} wrote:"
    r"|from: .+\n(sent|date|to): .+)$",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class ParsedMail:
    sender: str
    address: str
    answer_to: str
    subject: str
    message_id: str
    newsletter: bool
    message: EmailMessage


def parse(raw: bytes) -> ParsedMail:
    message = message_from_bytes(raw, policy=policy.default)
    sender, address = _person(_header(message, "From"))
    _, answer_to = _person(_header(message, "Reply-To"))
    return ParsedMail(
        sender=sender or address or "unknown",
        address=address,
        answer_to=answer_to or address,
        subject=_header(message, "Subject") or "(no subject)",
        message_id=_message_id(message),
        newsletter=bool(_header(message, "List-Unsubscribe") or _header(message, "List-Id")),
        message=message,
    )


def readable(mail: ParsedMail) -> str:
    """The text of a mail. Of a mail made like a web page, what a reader would see."""
    try:
        part = mail.message.get_body(("plain", "html"))
        if part is None:
            return ""
        content = str(part.get_content())
    except Exception:  # A strange encoding, a broken structure: there are many ways to be wrong.
        return "(This mail cannot be read as text.)"
    text = page_text(content) if part.get_content_subtype() == "html" else content
    text = _LINK.sub(_short_link, _clean(text))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def quoted_parts_removed(text: str) -> str:
    """Only what is new in a mail, without the older mails below it."""
    found = _QUOTE_STARTS.search(text)
    if found is not None and text[: found.start()].strip():
        text = text[: found.start()]
    lines = [line for line in text.splitlines() if not line.startswith(">")]
    return "\n".join(lines).strip() or text.strip()


def beginning(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= LONGEST_BEGINNING else f"{line[: LONGEST_BEGINNING - 1]}…"


def _header(message: EmailMessage, name: str) -> str:
    try:
        text = str(message.get(name, ""))
    except Exception:  # The standard library trips over some broken headers.
        return ""
    return " ".join(_clean(text).split())[:_LONGEST_HEADER]


def _person(header: str) -> tuple[str, str]:
    for name, address in getaddresses([header]):
        if _ADDRESS.fullmatch(address):
            return name.strip(), address
    return "", ""


def _message_id(message: EmailMessage) -> str:
    found = re.search(r"<[\x21-\x3b\x3d\x3f-\x7e]+>", _header(message, "Message-ID"))
    return found[0] if found else ""


def _clean(text: str) -> str:
    """Without characters that nobody sees."""
    return "".join(char for char in text if char.isprintable() or char in "\n\t ")


def _short_link(found: re.Match[str]) -> str:
    """Long addresses are for tracking. Where a link goes is enough."""
    if len(found[0]) <= _LONGEST_LINK:
        return found[0]
    try:
        return f"[link to {urlsplit(found[0]).hostname}]"
    except ValueError:
        return "[link]"
