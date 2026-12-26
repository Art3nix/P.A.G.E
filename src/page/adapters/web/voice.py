"""Talking to P.A.G.E through the web page.

The browser records and plays. Recognising words and making speech happen here, on the owner's own
hardware, so no recording leaves it. Only a sentence that starts with P.A.G.E's name counts, or one
that follows an answer right away. A sentence can ask for anything that a typed one can, but it can
never approve anything. Once the owner has taught P.A.G.E their voice, it answers to nobody else.
"""

import io
import wave
from collections.abc import Callable, Iterator
from threading import Lock

from page.adapters.recognition.owner import OwnerCheck
from page.adapters.speech.text import (
    WORTH_ASKING_SECONDS,
    addressed,
    for_speech,
    is_echo,
    spoken_pieces,
    talks_over,
    wants_quiet,
)
from page.core.chat import ChatView, Who
from page.core.errors import PageError
from page.core.ports import Audio, Speech

LARGEST_RECORDING = 1_000_000
"""About 25 seconds."""
LARGEST_PHOTO = 100_000
"""A photo of the camera, 640 pixels wide, has about 40,000 bytes."""
_RATES = range(8000, 48001)

type LoadSpeech = Callable[[], Speech]


class WebVoice:
    def __init__(self, load: LoadSpeech | None, owner: OwnerCheck | None = None) -> None:
        """`load` opens the speech models. That takes seconds and memory, so it waits for a use.

        Without `owner`, everybody counts.
        """
        self._load = load
        self._owner = owner
        self._speech: Speech | None = None
        self._saying = ""
        """What the page is playing, or played last."""
        self._lock = Lock()

    def wake(self) -> Speech:
        """Open the models if they are not open yet, or raise PageError that says what to do."""
        if self._load is None:
            raise PageError("speech_missing", "There is no voice here.")
        with self._lock:
            if self._speech is None:
                self._speech = self._load()
        if self._owner is not None:
            self._owner.wake()
        return self._speech

    def hear(
        self,
        samples: bytes,
        rate: int,
        *,
        following: bool,
        overlapped: bool = False,
        photo: bytes = b"",
    ) -> str | None:
        """What was said to P.A.G.E, without its name. None if it was not meant for it.

        `following` means that P.A.G.E has just spoken, so that a reply needs no name.
        `overlapped` means that this began before that was over, so it may be P.A.G.E's own voice.
        `photo` is what the camera saw. Raises PageError if somebody else spoke to P.A.G.E, or if
        there was something to hear but no words in it.
        """
        audio = recording(samples, rate)
        text = self.wake().transcribe(audio)
        if not text and (following or audio.seconds >= WORTH_ASKING_SECONDS):
            raise PageError(
                "not_understood",
                "I heard something, but could not make out any words."
                " If you meant me, please say it again, starting with \u201cPage\u201d.",
            )
        if overlapped and is_echo(text, self._saying):
            return None
        said = addressed(text, alone=following) if text else None
        if said is None or self._owner is None or self._owner.is_owner(audio, photo):
            return said
        raise PageError("not_recognised", "I did not recognise your voice, so I did nothing.")

    def interrupts(self, samples: bytes, rate: int) -> bool:
        """Whether somebody who may interrupt P.A.G.E has said a few words while it spoke.

        `samples` is the latest part of a sentence that may still go on.
        """
        audio = recording(samples, rate)
        return self._talked_over(audio, self.wake().transcribe(audio)) is not None

    def hear_over(self, samples: bytes, rate: int, *, photo: bytes = b"") -> str | None:
        """What was said while P.A.G.E spoke. None if it should just go on speaking.

        That is so for a cough, a "yes, yes", its own voice, and anybody but the owner. The text is
        empty if P.A.G.E should only be silent.
        """
        audio = recording(samples, rate)
        return self._talked_over(audio, self.wake().transcribe(audio), photo)

    def _talked_over(self, audio: Audio, text: str, photo: bytes = b"") -> str | None:
        if not talks_over(text, self._saying):
            return None
        said = addressed(text, alone=True) or ""
        if wants_quiet(said):
            return ""  # From anybody: silence does no harm, and one word is too short to tell.
        if self._owner is None or self._owner.is_owner(audio, photo):
            return said
        return None

    def say(self, text: str) -> Iterator[bytes]:
        """Speak a text sentence by sentence. Each is the content of a WAV file.

        A sentence is made when it is asked for, so whoever stops asking saves the work.
        """
        speech = self.wake()
        self._saying = for_speech(text, "on the screen")
        for piece in spoken_pieces(self._saying):
            yield _wav(speech.speak(piece))


def _wav(audio: Audio) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(audio.rate)
        out.writeframes(audio.samples)
    return file.getvalue()


def recording(samples: bytes, rate: int) -> Audio:
    """What the page recorded, or PageError if it cannot be sound."""
    if rate not in _RATES or not samples or len(samples) % 2:
        raise PageError("request_invalid", "The page sent something unexpected.")
    return Audio(samples, rate)


def latest_answer(chat: ChatView) -> str:
    """What to say after a question, or "" if there is nothing."""
    if chat.approval is not None:
        # Read out, so that the owner knows what the button on the screen would do.
        return f"I need your approval on the screen. {chat.approval.effect}"
    if not chat.lines or chat.lines[-1].who not in {Who.PAGE, Who.PROBLEM}:
        return ""
    return chat.lines[-1].text
