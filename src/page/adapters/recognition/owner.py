"""Deciding whether it is the owner who speaks.

A model turns a voice or a face into a row of numbers, called a print here. Two prints of the same
person point in nearly the same direction. P.A.G.E keeps only the owner's prints, in one file that
only its own user can read. Recordings and photos are not kept, and other people are never named or
remembered: the only answer is "the owner" or "not the owner".

The voice decides. The camera only changes how sure the voice has to be. A good recording or a photo
held up to the camera could fool both, so being recognised never approves anything.
"""

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock
from typing import Protocol

from page.adapters.keys import read_private, write_private
from page.core.errors import PageError
from page.core.ports import Audio

FILE = "owner-prints.json"
SAMPLES = 5
"""How many sentences, and how many photos, P.A.G.E learns from."""
SHORTEST_LESSON_SECONDS = 3

VOICE_ALONE = 0.42
"""How alike a voice has to be, from -1 to 1, if there is no camera."""
VOICE_IN_VIEW = 0.33
"""The same while the camera sees the owner. Short sentences often fall between the two."""
VOICE_OUT_OF_VIEW = 0.5
"""The same while the camera does not see the owner."""
SAME_FACE = 0.45
_SAME_LESSON = 0.36
"""Below this, a new sample is probably of somebody else, or spoiled by noise."""

type Print = tuple[float, ...]


class Senses(Protocol):
    """The models that measure voices and faces."""

    def voice(self, audio: Audio) -> Print | None:
        """Measure who is speaking. None if nobody is."""
        ...

    def faces(self, photo: bytes) -> Sequence[Print]:
        """Measure every face in a JPEG photo."""
        ...


type LoadSenses = Callable[[], Senses]


@dataclass(frozen=True)
class OwnerPrints:
    """What P.A.G.E knows of its owner's looks and voice."""

    voice: Print = ()
    faces: tuple[Print, ...] = ()


class OwnerCheck:
    """Learns the owner's voice and face, and tells whether a sentence came from the owner."""

    def __init__(self, data_dir: Path, load: LoadSenses) -> None:
        """`load` opens the models, which waits for the first use."""
        self._path = data_dir / FILE
        self._load = load
        self._senses: Senses | None = None
        self._lock = Lock()
        self._voices: list[Print] = []
        self._faces: list[Print] = []

    def known(self) -> OwnerPrints:
        """Read the prints, or raise PageError if the file is damaged or not private."""
        text = read_private(self._path)
        if text is None and not self._path.exists():
            return OwnerPrints()
        try:
            data = json.loads(text or "")
            prints = OwnerPrints(_print(data["voice"]), tuple(_print(row) for row in data["faces"]))
        except (ValueError, TypeError, KeyError):
            prints = OwnerPrints()
        if not prints.voice:
            # Not the same as knowing nobody: that would let everybody in.
            raise PageError(
                "prints_damaged",
                "I can't read what I know of your voice. Run `page owner --forget`, then teach me.",
            )
        return prints

    def wake(self) -> None:
        """Open the models if the owner is known, so that the first sentence is not slow."""
        if self.known().voice:
            self._open()

    def is_owner(self, audio: Audio, photo: bytes = b"") -> bool:
        """Whether the owner speaks. True for everybody until the owner's voice is learned."""
        known = self.known()
        if not known.voice:
            return True
        senses = self._open()
        heard = senses.voice(audio)
        if heard is None:
            return False
        needed = VOICE_ALONE
        if photo and known.faces:
            seen = any(
                _likeness(face, print_) >= SAME_FACE
                for face in senses.faces(photo)
                for print_ in known.faces
            )
            needed = VOICE_IN_VIEW if seen else VOICE_OUT_OF_VIEW
        return _likeness(heard, known.voice) >= needed

    def learn_voice(self, audio: Audio, *, first: bool) -> int:
        """Take one sentence of a lesson, and return how many are still needed.

        What was learned before stays in use until the last sentence replaces it.
        """
        if len(audio.samples) / 2 / audio.rate < SHORTEST_LESSON_SECONDS:
            raise PageError("too_short", "That was too short. Please read the whole sentence.")
        heard = self._open().voice(audio)
        if heard is None:
            raise PageError("nothing_heard", "I heard nobody. Please read it again.")
        with self._lock:
            if first:
                self._voices = []
            if self._voices and _likeness(heard, _middle(self._voices)) < _SAME_LESSON:
                raise PageError("differs", "That sounded different. Please read it again.")
            self._voices.append(heard)
            left = SAMPLES - len(self._voices)
            if left <= 0:
                self._save(OwnerPrints(_middle(self._voices), self._known_faces()))
                self._voices = []
            return max(left, 0)

    def learn_face(self, photo: bytes, *, first: bool) -> int:
        """Take one photo of a lesson, and return how many are still needed."""
        known = self.known()
        if not known.voice:
            raise PageError("voice_first", "Teach me your voice first.")
        faces = self._open().faces(photo)
        if not faces:
            raise PageError("no_face", "I see no face. Is there enough light?")
        if len(faces) > 1:
            raise PageError("many_faces", "I see more than one face. Please be alone in view.")
        with self._lock:
            if first:
                self._faces = []
            if self._faces and _likeness(faces[0], self._faces[0]) < SAME_FACE:
                raise PageError("differs", "That looked different. Please look at the camera.")
            self._faces.append(faces[0])
            left = SAMPLES - len(self._faces)
            if left <= 0:
                self._save(OwnerPrints(known.voice, tuple(self._faces)))
                self._faces = []
            return max(left, 0)

    def forget(self) -> None:
        """Delete the prints. Everybody can speak to P.A.G.E again. Safe to repeat."""
        with self._lock:
            self._voices, self._faces = [], []
            self._path.unlink(missing_ok=True)

    def _open(self) -> Senses:
        with self._lock:
            if self._senses is None:
                self._senses = self._load()
            return self._senses

    def _known_faces(self) -> tuple[Print, ...]:
        try:
            return self.known().faces
        except PageError:
            return ()  # A new lesson is how a damaged file gets repaired.

    def _save(self, prints: OwnerPrints) -> None:
        write_private(self._path, json.dumps(asdict(prints)))


def _print(row: list[float]) -> Print:
    made = tuple(float(number) for number in row)
    if not all(math.isfinite(number) for number in made):
        raise ValueError
    return made


def _middle(prints: Sequence[Print]) -> Print:
    """The average direction."""
    scaled = [[number / _length(row) for number in row] for row in prints]
    return tuple(sum(column) / len(prints) for column in zip(*scaled, strict=True))


def _likeness(one: Print, other: Print) -> float:
    """The cosine between two prints: 1 for the same direction, near 0 for strangers."""
    if len(one) != len(other):
        return -1  # Made by different models.
    return math.sumprod(one, other) / (_length(one) * _length(other))


def _length(row: Print) -> float:
    return math.hypot(*row) or 1
