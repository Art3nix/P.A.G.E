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

    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = Field(default="", pattern=r"^[A-Za-z0-9._:/-]*$", max_length=200)
    """The model that Ollama runs. Without one, only typed commands work."""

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

    @field_validator("ollama_url")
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
