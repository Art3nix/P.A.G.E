import pytest

from page.core.redact import REMOVED, redact, redact_values

# Put together here, so that no scanner takes these inventions for real secrets.
INVENTED = [
    "AIza" + "x" * 35,
    "sk-" + "a1b2c3d4" * 4,
    "ghp_" + "a1b2c3d4" * 5,
    "AKIA" + "ABCDEFGH12345678",
    "eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20,
    "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----",
]


@pytest.mark.parametrize("secret", INVENTED)
def test_known_shapes_are_removed(secret: str) -> None:
    assert redact(f"Use {secret} there") == f"Use {REMOVED} there"


@pytest.mark.parametrize(
    ("text", "clean"),
    [
        ("password: open sesame", f"password: {REMOVED} sesame"),
        ('{"api_key": "abc def"}', f'{{"api_key": {REMOVED}}}'),
        ("the passcode is 1234.", f"the passcode is {REMOVED}"),
        ("Authorization: Basic abc", f"Authorization: Basic {REMOVED}"),
        ("https://ada:tea@example.com/x", f"https://{REMOVED}@example.com/x"),
    ],
)
def test_named_secrets_are_removed(text: str, clean: str) -> None:
    assert redact(text) == clean


@pytest.mark.parametrize(
    "text",
    [
        "the secret is patience",
        "a basic understanding of tea",
        "write to ada@example.com",
        "task-1",
    ],
)
def test_ordinary_text_stays(text: str) -> None:
    assert redact(text) == text


def test_arguments_are_cleaned_inside() -> None:
    assert redact_values({"a": ["pwd=x", 1], "b": None}) == {"a": [f"pwd={REMOVED}", 1], "b": None}
