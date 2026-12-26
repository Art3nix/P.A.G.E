"""Long recordings, with a stand-in for a listening model that fails on them like the real one."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from page.adapters.speech import local
from page.adapters.speech.local import LocalSpeech
from page.adapters.speech.models import LISTENER, VOICES
from page.adapters.speech.pieces import LONGEST_PIECE, joined, short_pieces
from page.adapters.speech.sound import Samples
from page.core.ports import Audio

RATE = 16_000
MODEL_LIMIT = 148_350
"""Samples. Measured with the real model: one more, and it returns nothing."""


def talk(seconds: float, *pauses: float) -> Samples:
    """A steady tone that is silent for 0.2 seconds at each of `pauses`."""
    sound = np.sin(np.arange(int(seconds * RATE)) / 5).astype(np.float32)
    for pause in pauses:
        sound[int(pause * RATE) : int((pause + 0.2) * RATE)] = 0
    return sound


@pytest.mark.parametrize("seconds", [0, 0.01, 3, 8, 8.01, 11.4, 20, 60])
def test_pieces_are_short_and_leave_nothing_out(seconds: float) -> None:
    sound = talk(seconds)
    pieces = short_pieces(sound, RATE)
    assert np.array_equal(np.concatenate(pieces), sound)
    assert all(len(piece) <= LONGEST_PIECE * RATE for piece in pieces)
    assert len(pieces) == 1 or all(len(piece) for piece in pieces)


def test_a_cut_is_made_in_a_pause() -> None:
    first, second, third = short_pieces(talk(18, 2, 6, 12.5), RATE)
    assert 6 < len(first) / RATE < 6.2
    assert 12.5 < (len(first) + len(second)) / RATE < 12.7
    assert len(third)


def test_a_cut_does_not_end_a_sentence() -> None:
    assert joined(["Start at a quarter.", "", "To five."]) == "Start at a quarter To five."
    assert joined(["Will it rain?", "If so, stay."]) == "Will it rain? If so, stay."
    assert joined(["", ""]) == joined([]) == ""


class FakeModel:
    """Says how many pieces it has heard, and nothing if one is too long."""

    def __init__(self) -> None:
        self.heard = 0

    def create_stream(self) -> SimpleNamespace:
        stream = SimpleNamespace(result=SimpleNamespace(text=""), size=0)
        stream.accept_waveform = lambda _rate, sound: setattr(stream, "size", len(sound))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
        return stream

    def decode_stream(self, stream: SimpleNamespace) -> None:
        self.heard += 1
        if stream.size <= MODEL_LIMIT:
            stream.result.text = f" part {self.heard} "


def test_a_long_recording_is_heard_to_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voice = VOICES["amy"]
    for model in (LISTENER, voice.model):
        for name in model.needed:
            (tmp_path / "speech" / model.name / name).mkdir(parents=True)
    ears = FakeModel()

    def anything(**_: object) -> object:
        return None

    sherpa = SimpleNamespace(
        OfflineRecognizer=SimpleNamespace(from_moonshine_v2=lambda **_: ears),  # pyright: ignore[reportUnknownLambdaType]
        OfflineTtsVitsModelConfig=anything,
        OfflineTtsModelConfig=anything,
        OfflineTtsConfig=anything,
        OfflineTts=lambda _: None,  # pyright: ignore[reportUnknownLambdaType]
    )
    monkeypatch.setattr(local, "import_module", lambda _: sherpa)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    speech = LocalSpeech(tmp_path, voice)
    samples = (talk(11.4, 6) * 32767).astype("<i2").tobytes()
    assert speech.transcribe(Audio(samples, RATE)) == "part 1 part 2"
