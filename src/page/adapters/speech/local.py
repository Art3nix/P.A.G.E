"""Speech recognition and a voice that run on this machine, for free and offline."""

from importlib import import_module
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np

from page.adapters.speech.models import LISTENER, SPEAKER, model_folder
from page.core.ports import Audio

_THREADS = 2
_LOUDEST = 32767
_QUIET_BEFORE, _QUIET_AFTER = 0.2, 0.5
"""Seconds of silence around a sentence. Without them, the model makes up a last word."""


class LocalSpeech:
    """Loads both models once, which takes about 400 MB of memory. Implements `Speech`."""

    def __init__(self, data_dir: Path) -> None:
        ears = model_folder(data_dir, LISTENER)
        voice = model_folder(data_dir, SPEAKER)
        sherpa: Any = import_module("sherpa_onnx")  # It has no type information.
        self._lock = Lock()
        self._listener: Any = sherpa.OfflineRecognizer.from_moonshine_v2(
            encoder=str(ears / "encoder_model.ort"),
            decoder=str(ears / "decoder_model_merged.ort"),
            tokens=str(ears / "tokens.txt"),
            num_threads=_THREADS,
        )
        piper = sherpa.OfflineTtsVitsModelConfig(
            model=str(voice / "en_US-ljspeech-medium.onnx"),
            tokens=str(voice / "tokens.txt"),
            data_dir=str(voice / "espeak-ng-data"),
        )
        model = sherpa.OfflineTtsModelConfig(vits=piper, num_threads=_THREADS)
        self._speaker: Any = sherpa.OfflineTts(sherpa.OfflineTtsConfig(model=model))

    def transcribe(self, audio: Audio) -> str:
        samples = np.frombuffer(audio.samples, dtype="<i2").astype(np.float32) / (_LOUDEST + 1)
        with self._lock:
            stream = self._listener.create_stream()
            stream.accept_waveform(
                audio.rate,
                np.pad(samples, (int(_QUIET_BEFORE * audio.rate), int(_QUIET_AFTER * audio.rate))),
            )
            self._listener.decode_stream(stream)
            return str(stream.result.text).strip()

    def speak(self, text: str) -> Audio:
        with self._lock:
            made = self._speaker.generate(text)
        samples = np.clip(np.array(made.samples, dtype=np.float32), -1, 1) * _LOUDEST
        return Audio(samples.astype("<i2").tobytes(), int(made.sample_rate))
