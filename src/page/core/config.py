"""Settings, read from environment variables and validated once at startup."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from page.core.errors import PageError

PREFIX = "PAGE_"
DATABASE_NAME = "page.sqlite3"
BACKUP_FOLDER = "backups"
_GEMINI_MODEL = r"^gemini-[a-z0-9.-]{1,80}$"
_HOST_NAME = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?")


def _default_data_dir() -> Path:
    return Path.home() / ".local" / "share" / "page"


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    data_dir: Path
    timezone: str = "UTC"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    web_port: int = Field(default=8765, ge=1024, le=65535)
    web_hosts: str = ""
    """Extra host names, separated by commas, under which the web page may be opened."""

    address: str = Field(default="", max_length=40, pattern=r"^[^\x00-\x1f]*$")
    """How P.A.G.E addresses the owner, such as "boss". Empty for no special address."""

    voice: str = Field(default="clara", max_length=40)
    """The name of the voice that P.A.G.E speaks with. `find_voice` knows them."""

    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = Field(default="", pattern=r"^[A-Za-z0-9._:/-]*$", max_length=200)
    """The model that Ollama runs. Without one, only typed commands work."""

    cloud: bool = True
    """Whether cloud models may be used at all. They also need a key."""
    gemini_url: str = "https://generativelanguage.googleapis.com"
    gemini_fast_model: str = Field(default="gemini-3.5-flash-lite", pattern=_GEMINI_MODEL)
    """Answers when the local model cannot. Has the larger free quota."""
    gemini_strong_model: str = Field(default="gemini-3.8-flash", pattern=_GEMINI_MODEL)
    """Used where a conversation needs a stronger model, such as brainstorming."""

    discord_owner_id: int = Field(default=0, ge=0)
    """The only Discord user that the bot listens to."""
    discord_server_id: int = Field(default=0, ge=0)
    """The Discord server where the bot may join voice. Without one, only direct messages work."""
    discord_call_room_id: int = Field(default=0, ge=0)
    """The voice channel for private calls. The bot picks up when the owner enters it, and calls the
    owner there. Without one, it does neither."""

    @field_validator("data_dir")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        if not value.is_absolute():
            raise ValueError("must be an absolute path")
        return value

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as error:
            raise ValueError("must be an IANA time zone name") from error
        return value

    @field_validator("web_hosts")
    @classmethod
    def _host_names(cls, value: str) -> str:
        if value and not all(_HOST_NAME.fullmatch(host.strip()) for host in value.split(",")):
            raise ValueError("must be host names separated by commas, without ports or wildcards")
        return value

    @field_validator("ollama_url", "gemini_url")
    @classmethod
    def _plain_address(cls, value: str) -> str:
        parts = urlsplit(value)  # Raises ValueError for some bad addresses, as does `port`.
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.port == 0
            or parts.username is not None
            or parts.path.strip("/")
            or parts.query
            or parts.fragment
        ):
            raise ValueError("must look like http://127.0.0.1:11434")
        return value

    @field_validator("gemini_url")
    @classmethod
    def _encrypted(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" and parts.hostname not in {"127.0.0.1", "localhost"}:
            raise ValueError("must start with https://, because the key is sent there")
        return value

    @property
    def allowed_hosts(self) -> list[str]:
        extra = [host.strip().lower() for host in self.web_hosts.split(",") if host.strip()]
        return ["127.0.0.1", "localhost", *extra]

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def database_path(self) -> Path:
        return self.data_dir / DATABASE_NAME

    @property
    def backup_dir(self) -> Path:
        """Where P.A.G.E puts backups that it makes itself."""
        return self.data_dir / BACKUP_FOLDER


def load_settings(environ: Mapping[str, str]) -> Settings:
    """Build settings from PAGE_* variables. Errors name the variable but never show its value."""
    values: dict[str, object] = {
        key.removeprefix(PREFIX).lower(): value
        for key, value in environ.items()
        if key.startswith(PREFIX)
    }
    values.setdefault("data_dir", _default_data_dir())
    try:
        return Settings.model_validate(values)
    except ValidationError as error:
        problems = "; ".join(
            f"{PREFIX}{str(item['loc'][0]).upper()}: {_explain(item['type'], item['msg'])}"
            for item in error.errors(include_input=False, include_url=False)
        )
        raise PageError("config_invalid", f"Invalid settings. {problems}") from None


def _explain(kind: str, message: str) -> str:
    if kind == "extra_forbidden":
        return "unknown setting"
    return message.removeprefix("Value error, ")
