"""Recognising the owner, with invented voices and faces: a sample is a row of small numbers."""

import hashlib
import json
import stat
from pathlib import Path

import pytest

from page.adapters.recognition.models import FOLDER, RecognitionModel, download_models, model_file
from page.adapters.recognition.owner import FILE, SAMPLES, OwnerCheck, Print
from page.core.errors import PageError
from page.core.ports import Audio

OWNER, UNSURE, OTHER = b"\x0a\x00", b"\x04\x0a", b"\x00\x0a"
"""Voices that are 1, about 0.37 and 0 alike to the owner's."""


class FakeSenses:
    """Takes the first two samples of a sound, and each two bytes of a photo, as a print."""

    def voice(self, audio: Audio) -> Print | None:
        return (float(audio.samples[0]), float(audio.samples[1])) if any(audio.samples) else None

    def faces(self, photo: bytes) -> list[Print]:
        return [(float(photo[at]), float(photo[at + 1])) for at in range(0, len(photo), 2)]


def sound(voice: bytes, seconds: float = 4) -> Audio:
    return Audio(voice * int(8000 * seconds), 8000)


@pytest.fixture
def check(tmp_path: Path) -> OwnerCheck:
    return OwnerCheck(tmp_path / "data", FakeSenses)


def learn(check: OwnerCheck, voice: bytes = OWNER) -> None:
    for number in range(SAMPLES):
        assert check.learn_voice(sound(voice), first=number == 0) == SAMPLES - 1 - number


def learn_face(check: OwnerCheck) -> None:
    for number in range(SAMPLES):
        check.learn_face(OWNER, first=number == 0)


def test_everybody_counts_until_the_voice_is_learned(check: OwnerCheck) -> None:
    assert check.is_owner(sound(OTHER))
    learn(check)
    assert check.is_owner(sound(OWNER))
    assert not check.is_owner(sound(OTHER))
    assert not check.is_owner(sound(b"\0\0"))
    check.forget()
    check.forget()
    assert check.is_owner(sound(OTHER))


def test_the_camera_changes_how_sure_the_voice_must_be(check: OwnerCheck) -> None:
    learn(check)
    assert not check.is_owner(sound(UNSURE))
    assert not check.is_owner(sound(UNSURE), OWNER), "no face was learned yet"
    learn_face(check)
    assert not check.is_owner(sound(UNSURE))
    assert check.is_owner(sound(UNSURE), OWNER)
    assert check.is_owner(sound(UNSURE), OTHER + OWNER), "the owner is one of two in view"
    assert not check.is_owner(sound(UNSURE), OTHER)
    assert not check.is_owner(sound(OTHER), OWNER), "a face alone is never enough"
    assert check.is_owner(sound(OWNER), OTHER)


def test_an_unfinished_lesson_changes_nothing(check: OwnerCheck) -> None:
    learn(check)
    learn_face(check)
    check.learn_voice(sound(OTHER), first=True)
    assert check.is_owner(sound(OWNER))
    assert not check.is_owner(sound(OTHER))
    learn(check, OTHER)
    assert not check.is_owner(sound(OWNER))
    assert check.known().faces, "a new voice keeps the face"


def test_bad_samples_are_refused(check: OwnerCheck) -> None:
    def voice(audio: Audio, *, first: bool = False) -> str:
        with pytest.raises(PageError) as caught:
            check.learn_voice(audio, first=first)
        return caught.value.code

    def face(photo: bytes, *, first: bool = False) -> str:
        with pytest.raises(PageError) as caught:
            check.learn_face(photo, first=first)
        return caught.value.code

    assert voice(sound(OWNER, 1), first=True) == "too_short"
    assert voice(sound(b"\0\0"), first=True) == "nothing_heard"
    assert face(OWNER, first=True) == "voice_first"
    check.learn_voice(sound(OWNER), first=True)
    assert voice(sound(OTHER)) == "differs"
    learn(check)
    assert face(b"", first=True) == "no_face"
    assert face(OWNER + OTHER, first=True) == "many_faces"
    check.learn_face(OWNER, first=True)
    assert face(OTHER) == "differs"


def test_the_prints_are_private_and_hold_nothing_else(check: OwnerCheck, tmp_path: Path) -> None:
    learn(check)
    learn_face(check)
    path = tmp_path / "data" / FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert set(json.loads(path.read_text())) == {"voice", "faces"}
    path.chmod(0o644)
    with pytest.raises(PageError) as caught:
        check.is_owner(sound(OWNER))
    assert caught.value.code == "not_private"


@pytest.mark.parametrize("text", ["", "{", "{}", '{"voice": [], "faces": []}', '{"voice": [NaN]}'])
def test_a_damaged_file_lets_nobody_in(check: OwnerCheck, tmp_path: Path, text: str) -> None:
    learn(check)
    (tmp_path / "data" / FILE).write_text(text)
    with pytest.raises(PageError) as caught:
        check.is_owner(sound(OWNER))
    assert caught.value.code == "prints_damaged"
    learn(check)
    assert check.is_owner(sound(OWNER))


def test_prints_of_another_model_do_not_match(check: OwnerCheck, tmp_path: Path) -> None:
    learn(check)
    (tmp_path / "data" / FILE).write_text('{"voice": [1, 0, 0], "faces": []}')
    assert not check.is_owner(sound(OWNER))


def test_downloads_are_checked(tmp_path: Path) -> None:
    source = tmp_path / "model.onnx"
    source.write_bytes(b"invented")
    good = RecognitionModel(source.as_uri(), hashlib.sha256(b"invented").hexdigest())
    with pytest.raises(PageError) as caught:
        model_file(tmp_path, good)
    assert caught.value.code == "recognition_missing"
    with pytest.raises(PageError) as caught:
        download_models(tmp_path, (RecognitionModel(source.as_uri(), "0" * 64),))
    assert caught.value.code == "download_changed"
    assert list((tmp_path / FOLDER).iterdir()) == []
    download_models(tmp_path, (good,))
    source.unlink()
    download_models(tmp_path, (good,))
    assert model_file(tmp_path, good).read_bytes() == b"invented"
