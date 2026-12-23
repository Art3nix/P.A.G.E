"""The recognition models: which ones, where they are kept, and how to download them."""

import hashlib
import shutil
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from page.core.errors import PageError

FOLDER = "recognition"
_SPEAKERS = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models"
_OPENCV = (
    "https://media.githubusercontent.com/media/opencv/opencv_zoo"
    "/48b10fa505aeb51fbd127fc60a5c660040e823b7/models"
)
_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class RecognitionModel:
    """One model file. The checksum makes sure that it is the one that was tested."""

    url: str
    sha256: str

    @property
    def name(self) -> str:
        return self.url.rpartition("/")[2]


VOICE = RecognitionModel(
    f"{_SPEAKERS}/wespeaker_en_voxceleb_resnet34_LM.onnx",
    "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b",
)
FACE_FINDER = RecognitionModel(
    f"{_OPENCV}/face_detection_yunet/face_detection_yunet_2026may.onnx",
    "ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0",
)
FACE = RecognitionModel(
    f"{_OPENCV}/face_recognition_sface/face_recognition_sface_2021dec_int8.onnx",
    "2b0e941e6f16cc048c20aee0c8e31f569118f65d702914540f7bfdc14048d78a",
)


def model_file(data_dir: Path, model: RecognitionModel) -> Path:
    """Where a model is, or raise PageError if it was not downloaded."""
    path = data_dir / FOLDER / model.name
    if not path.is_file():
        raise PageError(
            "recognition_missing", "I can't recognise anyone yet. Run `page owner --download`."
        )
    return path


def download_models(
    data_dir: Path, models: tuple[RecognitionModel, ...] = (VOICE, FACE_FINDER, FACE)
) -> None:
    """Fetch the models that are missing, about 37 MB together."""
    target = data_dir / FOLDER
    for model in models:
        if (target / model.name).is_file():
            continue
        try:
            target.mkdir(mode=0o700, parents=True, exist_ok=True)
            _download(model, target)
        except OSError as error:
            raise PageError(
                "download_failed", f"Could not download {model.name} ({type(error).__name__})."
            ) from None


def _download(model: RecognitionModel, target: Path) -> None:
    with tempfile.TemporaryDirectory(dir=target) as folder:
        fresh = Path(folder) / model.name
        with (
            urllib.request.urlopen(model.url, timeout=_TIMEOUT_SECONDS) as source,  # noqa: S310
            fresh.open("wb") as file,
        ):
            shutil.copyfileobj(source, file)
        with fresh.open("rb") as file:
            found = hashlib.file_digest(file, "sha256").hexdigest()
        if found != model.sha256:
            raise PageError("download_changed", f"{model.name} is not the file that was tested.")
        fresh.rename(target / model.name)
