"""The bot token. It lives in a file that only the service user can read, never in a setting."""

import os
import re
from pathlib import Path

from page.adapters.keys import is_open_to_others
from page.core.errors import PageError

TOKEN_NAME = "discord-token"  # noqa: S105
_TOKEN = re.compile(r"[A-Za-z0-9_-]{18,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{20,}")


def save_token(data_dir: Path, token: str) -> None:
    """Check that it looks like a bot token, and store it."""
    token = token.strip()
    if not _TOKEN.fullmatch(token):
        raise PageError("token_invalid", "That does not look like a Discord bot token.")
    path = data_dir / TOKEN_NAME
    try:
        data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as file:
            file.write(f"{token}\n")
    except OSError:
        raise PageError("token_unavailable", f"Cannot write {path}.") from None


def read_token(data_dir: Path) -> str:
    path = data_dir / TOKEN_NAME
    try:
        if is_open_to_others(path):
            raise PageError("not_private", f"Others can read {path}. Run `chmod 600` on it.")
        token = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        raise PageError(
            "token_missing", "There is no bot token yet. Run `page discord --set-token`."
        ) from None
    except (OSError, UnicodeDecodeError):
        raise PageError("token_unavailable", f"Cannot read {path}.") from None
    if not _TOKEN.fullmatch(token):
        raise PageError("token_invalid", "The stored bot token is damaged. Set it again.")
    return token
