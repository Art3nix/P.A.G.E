"""Measuring voices and faces on this machine, for free and offline."""

from importlib import import_module
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np

from page.adapters.recognition.models import FACE, FACE_FINDER, VOICE, model_file
from page.adapters.recognition.owner import Print
from page.core.errors import PageError
from page.core.ports import Audio

_THREADS = 2
_LARGEST_SIDE = 640
"""Pixels. A larger photo is made smaller, which finds the faces near a camera just as well."""
_SURE_IT_IS_A_FACE = 0.8
_PIECE_SECONDS = 0.05
_QUIETER = 0.1
"""A piece this much quieter than the loudest one is silence."""
_SHORTEST_VOICE = 3
"""Pieces. Fewer are a click."""
_PIECES_AROUND = 3


class LocalSenses:
    """Loads the voice model, and the face models at the first photo. Implements `Senses`."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        sherpa: Any = import_module("sherpa_onnx")  # It has no type information.
        config = sherpa.SpeakerEmbeddingExtractorConfig(
            model=str(model_file(data_dir, VOICE)), num_threads=_THREADS
        )
        self._voices: Any = sherpa.SpeakerEmbeddingExtractor(config)
        self._cv: Any = None
        self._finder: Any = None
        self._faces: Any = None
        self._lock = Lock()

    def voice(self, audio: Audio) -> Print | None:
        samples = np.frombuffer(audio.samples, dtype="<i2").astype(np.float32) / 32768
        size = int(audio.rate * _PIECE_SECONDS)
        pieces = samples[: len(samples) // size * size].reshape(-1, size)
        loudness = np.sqrt((pieces**2).mean(axis=1))
        loud = np.flatnonzero(loudness > loudness.max(initial=0) * _QUIETER)
        if len(loud) < _SHORTEST_VOICE:
            return None
        # Without the silence around it, which sounds alike for everybody. Pauses inside stay:
        # cutting them out made one person sound like two in tests.
        start = max(0, int(loud[0]) - _PIECES_AROUND)
        voiced = pieces[start : int(loud[-1]) + 1 + _PIECES_AROUND]
        with self._lock:
            stream = self._voices.create_stream()
            stream.accept_waveform(audio.rate, voiced.reshape(-1))
            stream.input_finished()
            return tuple(float(number) for number in self._voices.compute(stream))

    def faces(self, photo: bytes) -> list[Print]:
        with self._lock:
            self._open_eyes()
            image = self._cv.imdecode(np.frombuffer(photo, np.uint8), self._cv.IMREAD_COLOR)
            if image is None:
                raise PageError("request_invalid", "The page sent something unexpected.")
            shrink = _LARGEST_SIDE / max(image.shape[:2])
            if shrink < 1:
                image = self._cv.resize(
                    image, None, fx=shrink, fy=shrink, interpolation=self._cv.INTER_AREA
                )
            self._finder.setInputSize((image.shape[1], image.shape[0]))
            _, found = self._finder.detect(image)
            if found is None:
                return []
            prints = (self._faces.feature(self._faces.alignCrop(image, face)) for face in found)
            return [tuple(float(number) for number in row.reshape(-1)) for row in prints]

    def _open_eyes(self) -> None:
        if self._faces is not None:
            return
        try:
            self._cv = import_module("cv2")
        except ImportError:
            raise PageError(
                "not_installed", "To recognise your face, run `uv sync` with `--extra face`."
            ) from None
        self._cv.utils.logging.setLogLevel(self._cv.utils.logging.LOG_LEVEL_ERROR)
        self._finder = self._cv.FaceDetectorYN.create(
            str(model_file(self._data_dir, FACE_FINDER)), "", (320, 320), _SURE_IT_IS_A_FACE
        )
        self._faces = self._cv.FaceRecognizerSF.create(str(model_file(self._data_dir, FACE)), "")
