"""Keeps the owner's secrets, each in a file of its own that only this user can read."""

import os
import re
import stat
import sys
from pathlib import Path

from page.core.errors import PageError


def save_secret(data_dir: Path, name: str, secret: str, service: str) -> None:
    """Store a key, in place of an older one."""
    secret = secret.strip()
    if not re.fullmatch(r"[\x21-\x7e]{20,300}", secret):
        raise PageError(
            "key_invalid", f"That does not look like a {service} key. Nothing was saved."
        )
    write_private(data_dir / name, secret)


def read_secret(data_dir: Path, name: str) -> str | None:
    """Return a key, or None if there is none. Refuses one that other users can read."""
    return read_private(data_dir / name)


def write_private(path: Path, text: str) -> None:
    """Write a file that only this user can read, in place of an older one."""
    fresh = path.with_name(f"{path.name}.new")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fresh.unlink(missing_ok=True)
        with os.fdopen(os.open(fresh, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            file.write(f"{text}\n")
        fresh.replace(path)
    except OSError:
        raise PageError("key_unavailable", f"Cannot write {path}.") from None


def is_open_to_others(path: Path) -> bool:
    """Whether other users of this computer could read a file.

    Windows does not say it this way. There, a folder below the user's own is closed to others.
    """
    return sys.platform != "win32" and bool(stat.S_IMODE(path.stat().st_mode) & 0o077)


def read_private(path: Path) -> str | None:
    """Return the text of a private file, or None if it is missing or empty."""
    try:
        if is_open_to_others(path):
            raise PageError(
                "not_private", f"Other users can read {path}. Run `chmod 600` on it, then retry."
            )
        return path.read_text(encoding="ascii").strip() or None
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        raise PageError("key_unavailable", f"Cannot read {path}.") from None
