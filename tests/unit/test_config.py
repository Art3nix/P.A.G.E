import re
from pathlib import Path

import pytest

from page.core.config import PREFIX, Settings, load_settings
from page.core.errors import PageError


def test_defaults_are_neutral() -> None:
    settings = load_settings({"PATH": "/bin"})
    assert settings.timezone == "UTC"
    assert settings.database_path.name == "page.sqlite3"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PAGE_DATA_DIR", "relative-secret"),
        ("PAGE_TIMEZONE", "Secret/Place"),
        ("PAGE_TIMEZONE", "../secret"),
        ("PAGE_LOG_LEVEL", "secret"),
        ("PAGE_UNKNOWN", "secret"),
        ("PAGE_WEB_PORT", "80"),
        ("PAGE_WEB_HOSTS", "*"),
        ("PAGE_OLLAMA_URL", "secret.example"),
        ("PAGE_OLLAMA_URL", "http://user:secret@host"),
        ("PAGE_OLLAMA_URL", "http://host:secret"),
        ("PAGE_OLLAMA_MODEL", "a secret"),
        ("PAGE_WEB_HOSTS", "secret.example:8765"),
    ],
)
def test_errors_name_the_variable_but_not_the_value(name: str, value: str) -> None:
    with pytest.raises(PageError) as caught:
        load_settings({name: value})
    assert name in caught.value.message
    assert value not in caught.value.message


def test_extra_hosts_are_added_to_this_machine() -> None:
    settings = load_settings({"PAGE_WEB_HOSTS": "Page.example, other.example"})
    assert settings.allowed_hosts == ["127.0.0.1", "localhost", "page.example", "other.example"]


def test_the_example_lists_every_setting() -> None:
    example = (Path(__file__).parents[2] / ".env.example").read_text(encoding="utf-8")
    listed = re.findall(rf"^#({PREFIX}[A-Z_]+)=", example, re.MULTILINE)
    assert sorted(listed) == sorted(PREFIX + name.upper() for name in Settings.model_fields)
