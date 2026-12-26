"""Storing the bot token, and downloading speech models."""

import hashlib
import io
import tarfile
from pathlib import Path

import pytest
from fake_discord import TOKEN

from page.adapters.discord.access import TOKEN_NAME, read_token, save_token
from page.adapters.speech import models
from page.adapters.speech.models import (
    VOICES,
    SpeechModel,
    download_models,
    find_voice,
    model_folder,
)
from page.core.config import Settings
from page.core.errors import PageError


def test_the_token_is_private(tmp_path: Path) -> None:
    with pytest.raises(PageError, match="--set-token"):
        read_token(tmp_path)
    with pytest.raises(PageError, match="does not look like") as caught:
        save_token(tmp_path, "wrong secret")
    assert "secret" not in caught.value.message
    save_token(tmp_path, f" {TOKEN}\n")
    path = tmp_path / TOKEN_NAME
    assert path.stat().st_mode & 0o777 == 0o600
    assert read_token(tmp_path) == TOKEN
    path.chmod(0o644)
    with pytest.raises(PageError, match="chmod 600"):
        read_token(tmp_path)


def test_a_model_is_used_only_if_it_is_the_tested_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "archive"
    with tarfile.open(archive, "w:bz2") as tar:
        entry = tarfile.TarInfo("tiny/tokens.txt")
        entry.size = 2
        tar.addfile(entry, io.BytesIO(b"ok"))
    monkeypatch.setattr(SpeechModel, "url", archive.as_uri())
    data_dir = tmp_path / "data"

    changed = SpeechModel("tiny", "x", "0" * 64, ("tokens.txt",))
    with pytest.raises(PageError, match="not the file that was tested"):
        download_models(data_dir, (changed,))
    with pytest.raises(PageError, match="--download-speech"):
        model_folder(data_dir, changed)

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    right = SpeechModel("tiny", "x", digest, ("tokens.txt",))
    download_models(data_dir, (right,))
    assert (model_folder(data_dir, right) / "tokens.txt").read_text() == "ok"
    assert [item.name for item in (data_dir / models.FOLDER).iterdir()] == ["tiny"]
    archive.unlink()
    download_models(data_dir, (right,))  # Already there, so nothing is fetched.


def test_a_voice_is_chosen_by_name() -> None:
    assert find_voice(Settings(data_dir=Path("/data")).voice) is VOICES["clara"]
    assert find_voice(" Amy ") is VOICES["amy"]
    with pytest.raises(PageError, match="PAGE_VOICE must be one of: clara, nora"):
        find_voice("nobody")
