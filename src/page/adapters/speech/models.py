"""The speech models: which ones, where they are kept, and how to download them."""

import hashlib
import shutil
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from page.core.errors import PageError

FOLDER = "speech"
_RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class SpeechModel:
    """One archive of model files. The checksum makes sure that it is the one that was tested."""

    name: str
    group: str
    sha256: str
    needed: tuple[str, ...]

    @property
    def url(self) -> str:
        return f"{_RELEASES}/{self.group}/{self.name}.tar.bz2"


LISTENER = SpeechModel(
    "sherpa-onnx-moonshine-base-en-quantized-2026-02-27",
    "asr-models",
    "43232c1d13013d37317163baec3135bd771a186a4356f28c889bab453bb0e891",
    ("encoder_model.ort", "decoder_model_merged.ort", "tokens.txt"),
)
SPEAKER = SpeechModel(
    "vits-piper-en_US-ljspeech-medium-int8",
    "tts-models",
    "24dc3bd77dd48c291e52c297878d3437c9492f245d823d7f6a06c4bbb67f4b6b",
    ("en_US-ljspeech-medium.onnx", "tokens.txt", "espeak-ng-data"),
)


def model_folder(data_dir: Path, model: SpeechModel) -> Path:
    """Where a model is, or raise PageError if it is not complete."""
    folder = data_dir / FOLDER / model.name
    if not all((folder / name).exists() for name in model.needed):
        raise PageError(
            "speech_missing", "I can't hear or speak yet. Run `page discord --download-speech`."
        )
    return folder


def download_models(data_dir: Path, models: tuple[SpeechModel, ...] = (LISTENER, SPEAKER)) -> None:
    """Fetch the models that are missing, about 130 MB together."""
    target = data_dir / FOLDER
    for model in models:
        try:
            model_folder(data_dir, model)
        except PageError:
            try:
                target.mkdir(mode=0o700, parents=True, exist_ok=True)
                _download(model, target)
            except (OSError, tarfile.TarError) as error:
                raise PageError(
                    "download_failed", f"Could not download {model.name} ({type(error).__name__})."
                ) from None


def _download(model: SpeechModel, target: Path) -> None:
    with tempfile.TemporaryDirectory(dir=target) as name:
        archive = Path(name) / "archive"
        with (
            urllib.request.urlopen(model.url, timeout=_TIMEOUT_SECONDS) as source,  # noqa: S310
            archive.open("wb") as file,
        ):
            shutil.copyfileobj(source, file)
        with archive.open("rb") as file:
            found = hashlib.file_digest(file, "sha256").hexdigest()
        if found != model.sha256:
            raise PageError("download_changed", f"{model.name} is not the file that was tested.")
        with tarfile.open(archive) as tar:
            tar.extractall(name, filter="data")
        shutil.rmtree(target / model.name, ignore_errors=True)
        (Path(name) / model.name).rename(target / model.name)
