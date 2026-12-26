"""Hearing the owner in a voice call, and nobody else.

discord.py can speak in a call but not listen, so this reads the sound packets itself. Each packet
is encrypted twice: on its way to Discord's server, and end to end between the people in the call
(DAVE). Packets of anyone but the owner are dropped before they are decrypted.

Discord sends no packets while somebody is silent, so a pause in the packets ends a sentence.
"""

import audioop
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import davey
import discord
import nacl.exceptions
import nacl.secret
from discord.gateway import DiscordVoiceWebSocket
from discord.opus import Decoder, OpusError
from discord.voice_state import VoiceConnectionState

from page.core.logging import log_failure
from page.core.ports import Audio

PAUSE_SECONDS = 0.8
"""How long the owner is silent before the sentence counts as finished."""
SHORTEST_SECONDS = 0.3
"""Anything shorter is a click or a cough."""
LONGEST_SECONDS = 60
ENCRYPTION = "aead_xchacha20_poly1305_rtpsize"
_RATE = 48_000
_FRAME_SECONDS = 0.02
_SILENCE = b"\xf8\xff\xfe"
_OPUS_PAYLOAD = 120
_SPEAKING, _VIDEO, _DISCONNECT = 5, 12, 13


class EndToEnd(Protocol):
    """The part of `davey.DaveSession` that is needed here."""

    ready: bool

    def decrypt(self, user_id: int, media_type: davey.MediaType, packet: bytes) -> bytes: ...


@dataclass(frozen=True)
class Keys:
    """What is needed to open a packet right now. Both change during a call."""

    transport: bytes
    end_to_end: EndToEnd | None
    """None if the call is not encrypted end to end."""


@dataclass
class _Sentence:
    started: float
    last: float
    decoder: Decoder = field(default_factory=Decoder)
    sound: bytearray = field(default_factory=bytearray)
    voiced: float = 0


class OwnerEar:
    """Turns the owner's packets into sentences. Everything runs on the bot's event loop."""

    def __init__(
        self,
        owner_id: int,
        heard: Callable[[Audio], None],
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._owner_id = owner_id
        self._heard = heard
        self._now = now
        self._source: int | None = None
        """The number that marks the owner's packets in this call."""
        self._sequence: int | None = None
        self._sentence: _Sentence | None = None

    def event(self, code: int, data: dict[str, object]) -> None:
        """Learn from the voice gateway which packets are the owner's."""
        if code not in {_SPEAKING, _VIDEO, _DISCONNECT}:
            return
        if str(data.get("user_id")) != str(self._owner_id):
            return
        source = data.get("ssrc" if code == _SPEAKING else "audio_ssrc")
        if code == _DISCONNECT:
            self._source = None
        elif isinstance(source, int) and source and source != self._source:
            self._source = source
            self._sequence = None

    def packet(self, data: bytes, keys: Keys) -> None:
        """Take one packet from the network."""
        if self._source is None:
            self._source = self._recognise(data, keys)
        if self._source is None or not _is_sound(data, self._source):
            return
        sequence = int.from_bytes(data[2:4])
        if self._sequence is not None and not 0 < (sequence - self._sequence) % 65536 < 32768:
            return  # A repeat, or too late to fit in.
        try:
            frame = _open(data, keys, self._owner_id)
        except (nacl.exceptions.CryptoError, ValueError, IndexError):
            return
        except Exception as error:
            # The end-to-end keys change whenever somebody joins, and a few packets get lost.
            log_failure("discord.decrypt", type(error).__name__)
            return
        self._sequence = sequence
        if frame is not None:
            self._add(frame)

    @property
    def voiced(self) -> float | None:
        """How many seconds of the current sentence have sound. None if the owner is silent."""
        return self._sentence.voiced if self._sentence else None

    def latest(self, seconds: float) -> Audio:
        """The end of the sentence that the owner is still speaking."""
        sound = self._sentence.sound if self._sentence else b""
        return Audio(bytes(sound[-2 * int(seconds * _RATE) :]), _RATE)

    def tick(self) -> None:
        """Notice that the owner stopped speaking. Call it a few times per second."""
        sentence = self._sentence
        if sentence is not None and self._now() - sentence.last >= PAUSE_SECONDS:
            self._finish(sentence)

    def _recognise(self, data: bytes, keys: Keys) -> int | None:
        """Find the owner's packets if Discord did not say which they are.

        Everybody has an end-to-end key of their own, so only the owner's packets open with it.
        """
        source = int.from_bytes(data[8:12])
        if keys.end_to_end is None or not _is_sound(data, source):
            return None
        try:
            return source if _open(data, keys, self._owner_id) is not None else None
        except Exception:
            # Not worth a line in the log: this is what a packet of somebody else does.
            return None

    def _add(self, frame: bytes) -> None:
        now = self._now()
        if self._sentence is None:
            self._sentence = _Sentence(now, now)
        sentence = self._sentence
        try:
            stereo = sentence.decoder.decode(frame, fec=False)
        except OpusError as error:
            log_failure("discord.decode", type(error).__name__)
            return
        gap = now - sentence.last - _FRAME_SECONDS
        if gap > 5 * _FRAME_SECONDS:
            sentence.sound += bytes(2 * int(min(gap, PAUSE_SECONDS) * _RATE))
        mono = audioop.tomono(stereo, 2, 0.5, 0.5)
        sentence.sound += mono
        sentence.voiced += len(mono) / 2 / _RATE
        sentence.last = now
        if now - sentence.started >= LONGEST_SECONDS:
            self._finish(sentence)

    def _finish(self, sentence: _Sentence) -> None:
        self._sentence = None
        if sentence.voiced >= SHORTEST_SECONDS:
            self._heard(Audio(bytes(sentence.sound), _RATE))


class ListeningClient(discord.VoiceClient):
    """A voice connection that passes what it receives to an `OwnerEar`."""

    def __init__(
        self, client: discord.Client, channel: discord.abc.Connectable, ear: OwnerEar
    ) -> None:
        # Discord may say which packets are the owner's while the connection is still being made.
        self.ear = ear
        super().__init__(client, channel)

    def create_connection_state(self) -> VoiceConnectionState:
        return VoiceConnectionState(self, hook=self._on_event)

    def listen(self) -> None:
        """Start to take sound. Only possible once connected."""
        self._connection.add_socket_listener(self._on_packet)

    def has_keys(self) -> bool:
        """Whether the end-to-end keys are agreed. Before that, nobody can hear the other."""
        return self._connection.dave_protocol_version == 0 or self._connection.can_encrypt

    async def _on_event(self, _: DiscordVoiceWebSocket, message: dict[str, object]) -> None:
        code, data = message.get("op"), message.get("d")
        if isinstance(code, int) and isinstance(data, dict):
            self.ear.event(code, data)  # pyright: ignore[reportUnknownArgumentType]

    def _on_packet(self, data: bytes) -> None:
        # Called in discord.py's own thread. The keys belong to the event loop.
        self.loop.call_soon_threadsafe(self._take, data)

    def _take(self, data: bytes) -> None:
        state = self._connection
        if state.mode != ENCRYPTION or not state.secret_key:
            return
        encrypted = state.dave_protocol_version > 0
        self.ear.packet(
            data, Keys(bytes(state.secret_key), state.dave_session if encrypted else None)
        )


class CallSound(discord.AudioSource):
    """Sound made by P.A.G.E, in the format that Discord wants."""

    def __init__(self, audio: Audio) -> None:
        samples, _ = audioop.ratecv(audio.samples, 2, 1, audio.rate, _RATE, None)
        self._sound = audioop.tostereo(samples, 2, 1, 1)
        self._position = 0

    def read(self) -> bytes:
        size = discord.opus.Encoder.FRAME_SIZE
        part = self._sound[self._position : self._position + size]
        self._position += size
        return part.ljust(size, b"\0") if part else b""


def _is_sound(data: bytes, source: int) -> bool:
    return (
        len(data) > 12
        and data[0] >> 6 == 2
        and data[1] & 0x7F == _OPUS_PAYLOAD
        and int.from_bytes(data[8:12]) == source
    )


def _open(data: bytes, keys: Keys, owner_id: int) -> bytes | None:
    """Decrypt a packet. None if it holds no sound."""
    first = data[0]
    extended = bool(first & 0x10)
    header_size = 12 + 4 * (first & 0x0F) + (4 if extended else 0)
    header, sealed, counter = data[:header_size], data[header_size:-4], data[-4:]
    content = nacl.secret.Aead(keys.transport).decrypt(sealed, header, counter.ljust(24, b"\0"))
    if extended:
        content = content[4 * int.from_bytes(header[-2:]) :]
    if first & 0x20:
        content = content[: -content[-1]]
    if not content or content == _SILENCE:
        return None
    if keys.end_to_end is None:
        return content
    if not keys.end_to_end.ready:
        return None
    return keys.end_to_end.decrypt(owner_id, davey.MediaType.audio, content)
