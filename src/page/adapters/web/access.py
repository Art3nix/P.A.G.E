"""Who may use the web page: only the owner, and only from the page itself."""

import hashlib
import hmac
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from starlette.requests import Request

from page.core.errors import PageError

COOKIE = "page_session"
KEY_NAME = "web-key"
LAPTOP_KEY_NAME = "laptop-key"
RECORDING = "audio/l16"
"""What the page calls a recording: signed 16-bit samples, one channel."""
PHOTO = "image/jpeg"


def sign_in_key(data_dir: Path) -> str:
    """Return the sign-in key, creating it on first use in a file only this user can read."""
    return _key(data_dir / KEY_NAME)


def laptop_key(data_dir: Path) -> str:
    """The same for the key of the owner's laptop, which opens only the way to its orders."""
    return _key(data_dir / LAPTOP_KEY_NAME)


def _key(path: Path) -> str:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            key = path.read_text(encoding="ascii").strip()
        else:
            key = secrets.token_urlsafe(24)
            with os.fdopen(descriptor, "w", encoding="ascii") as file:
                file.write(f"{key}\n")
    except (OSError, UnicodeDecodeError):
        raise PageError("key_unavailable", f"Cannot use the key at {path}.") from None
    if len(key) < 20:
        raise PageError("key_invalid", f"{path} is damaged. Delete it to get a new key.")
    return key


def replace_key(data_dir: Path) -> str:
    """Make a new key. Every device has to sign in again once the page is restarted."""
    (data_dir / KEY_NAME).unlink(missing_ok=True)
    return sign_in_key(data_dir)


def replace_laptop_key(data_dir: Path) -> str:
    """Make a new key for the laptop. The old one stops working at once."""
    (data_dir / LAPTOP_KEY_NAME).unlink(missing_ok=True)
    return laptop_key(data_dir)


def cookie_value(key: str) -> str:
    """What a signed-in browser holds. The key cannot be worked out from it."""
    return hmac.new(key.encode(), b"page web session", hashlib.sha256).hexdigest()


def is_key(given: str, key: str) -> bool:
    return hmac.compare_digest(given.strip().encode(), key.encode())


def is_signed_in(request: Request, key: str) -> bool:
    given = request.cookies.get(COOKIE, "")
    return hmac.compare_digest(given.encode(), cookie_value(key).encode())


def is_the_laptop(request: Request, data_dir: Path) -> bool:
    """Whether a request comes from the owner's laptop. Nobody is, until `page laptop-key` ran."""
    kind, _, given = request.headers.get("authorization", "").partition(" ")
    if kind.lower() != "bearer" or not (data_dir / LAPTOP_KEY_NAME).exists():
        return False
    return is_key(given, laptop_key(data_dir))


def is_from_the_page(request: Request) -> bool:
    """Whether a change was sent by P.A.G.E's own page, and not by another website."""
    # A browser asks first before another website may send one of these.
    kind = request.headers.get("content-type", "").partition(";")[0].strip()
    if kind not in {"application/json", RECORDING, PHOTO}:
        return False
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return False
    origin = request.headers.get("origin")
    return origin is None or urlsplit(origin).netloc == request.headers.get("host")
