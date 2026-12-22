"""Settings, read from environment variables and validated once at startup."""

from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from page.core.errors import PageError

PREFIX = "PAGE_"
DATABASE_NAME = "page.sqlite3"


def _default_data_dir() -> Path:
    return Path.home() / ".local" / "share" / "page"


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    data_dir: Path
    timezone: str = "UTC"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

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
