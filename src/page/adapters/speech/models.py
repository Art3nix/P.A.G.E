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


@dataclass(frozen=True)
class Voice:
    """Somebody P.A.G.E can sound like. `speaker` counts the people in a model that has several."""

    model: SpeechModel
    speaker: int = 0

    @property
    def network(self) -> str:
        """The name of the file with the model itself."""
        return self.model.needed[0]


def _piper(name: str, sha256: str) -> SpeechModel:
    # The archives that end in -int8 are smaller, but take four times as long to speak.
    files = (f"{name}.onnx", "tokens.txt", "espeak-ng-data")
    return SpeechModel(f"vits-piper-{name}", "tts-models", sha256, files)


_MANY = _piper(
    "en_US-libritts_r-medium", "10dc268f3e371696d721486123e2705a9fc1faa113491979fde4d88dba1f1b1c"
)
VOICES = {
    "clara": Voice(_MANY, 321),
    "nora": Voice(_MANY, 4),
    "ivy": Voice(_MANY, 377),
    "linda": Voice(
        _piper(
            "en_US-ljspeech-medium",
            "3dfb4b759d8be032a4903a9538d128b0fda2a06ab1de6cbc2d93a97e2dd83dba",
        )
    ),
    "amy": Voice(
        _piper(
            "en_US-amy-medium", "9a5d1fc497f85e8022b785bff5f8105203b1e33099ee6265203efc70b0cb0264"
        )
    ),
    "heather": Voice(
        _piper(
            "en_US-hfc_female-medium",
            "3fffdceb0c65bd9415a085d09c3cb88cc82f9d74a6ca453f8ce7fc5eaee81ff8",
        )
    ),
    "jenny": Voice(
        _piper(
            "en_GB-jenny_dioco-medium",
            "a0888024569bafbefc05a4b48ddf8419d8dbbf3205f4af37cf7c6f1a87cc20c5",
        )
    ),
}
"""The voices that `PAGE_VOICE` can name. All of them speak equally fast."""


def find_voice(name: str) -> Voice:
    """The voice with this name, or raise PageError that lists the names."""
    voice = VOICES.get(name.strip().lower())
    if voice is None:
        raise PageError("voice_unknown", f"PAGE_VOICE must be one of: {', '.join(VOICES)}.")
    return voice


def model_folder(data_dir: Path, model: SpeechModel) -> Path:
    """Where a model is, or raise PageError if it is not complete."""
    folder = data_dir / FOLDER / model.name
    if not all((folder / name).exists() for name in model.needed):
        raise PageError(
            "speech_missing", "I can't hear or speak yet. Run `page discord --download-speech`."
        )
    return folder


def download_models(data_dir: Path, models: tuple[SpeechModel, ...]) -> None:
    """Fetch the models that are missing. `LISTENER` and one voice have up to 200 MB together."""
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
