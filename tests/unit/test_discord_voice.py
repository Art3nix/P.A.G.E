"""Opening sound packets and finding sentences in them, without a connection."""

import audioop

import davey
from discord.opus import Encoder
from fake_discord import KEY, OWNER, OWNER_SOUND, STRANGER_SOUND, seal

from page.adapters.discord.voice import LONGEST_SECONDS, CallSound, Keys, OwnerEar
from page.core.ports import Audio

OPEN = Keys(KEY, None)
SILENCE = b"\xf8\xff\xfe"
FRAME = Encoder().encode(b"\1\2" * (Encoder.FRAME_SIZE // 2), Encoder.SAMPLES_PER_FRAME)


class Ear(OwnerEar):
    """An ear with a clock that the test moves."""

    def __init__(self) -> None:
        self.time = 100.0
        self.sentences: list[Audio] = []
        super().__init__(OWNER, self.sentences.append, lambda: self.time)
        self.event(5, {"user_id": str(OWNER), "ssrc": OWNER_SOUND, "speaking": 1})

    def listen(self, first: int, count: int, source: int = OWNER_SOUND) -> None:
        for number in range(first, first + count):
            self.time += 0.02
            self.packet(seal(FRAME, number, source), OPEN)
            self.tick()

    def wait(self, seconds: float) -> None:
        self.time += seconds
        self.tick()


class OwnerEarWithoutNames(Ear):
    def event(self, code: int, data: dict[str, object]) -> None:
        del code, data


class FakeDave:
    """Marks a frame instead of encrypting it."""

    def __init__(self) -> None:
        self.ready = True
        self.broken = False

    def decrypt(self, user_id: int, media_type: davey.MediaType, packet: bytes) -> bytes:
        if self.broken or user_id != OWNER or media_type is not davey.MediaType.audio:
            raise RuntimeError("no key")
        return packet.removeprefix(b"locked")


def length(audio: Audio) -> float:
    return round(len(audio.samples) / 2 / audio.rate, 2)


def test_a_pause_ends_a_sentence_and_a_short_one_does_not() -> None:
    ear = Ear()
    ear.listen(1, 25)
    ear.wait(0.5)
    ear.listen(26, 25)
    assert ear.sentences == []
    ear.wait(1)
    assert [length(sentence) for sentence in ear.sentences] == [1.5]


def test_a_sentence_can_be_looked_at_before_it_ends() -> None:
    ear = Ear()
    assert ear.voiced is None
    assert ear.latest(1).samples == b""
    ear.listen(1, 100)
    assert ear.voiced is not None
    assert round(ear.voiced, 2) == 2
    assert length(ear.latest(0.5)) == 0.5
    assert length(ear.latest(4)) == 2
    ear.wait(1)
    assert ear.voiced is None


def test_coughs_are_ignored_and_endless_talk_is_cut() -> None:
    ear = Ear()
    ear.listen(1, 5)
    ear.wait(1)
    assert ear.sentences == []
    ear.listen(10, LONGEST_SECONDS * 50 + 5)
    assert len(ear.sentences) == 1


def test_only_the_owners_intact_packets_count() -> None:
    ear = Ear()
    ear.listen(1, 30, STRANGER_SOUND)
    ear.packet(b"", OPEN)
    ear.packet(b"\x80\x78" + bytes(6) + OWNER_SOUND.to_bytes(4) + b"junk", OPEN)
    for number in range(1, 30):
        packet = seal(FRAME, number, OWNER_SOUND)
        ear.packet(packet[:20] + b"?" + packet[21:], OPEN)
        ear.packet(packet, Keys(bytes(32), None))
        ear.packet(seal(SILENCE, number, OWNER_SOUND), OPEN)
    ear.wait(1)
    assert ear.sentences == []

    ear.event(13, {"user_id": str(OWNER)})
    ear.listen(50, 30)
    ear.wait(1)
    assert ear.sentences == []


def test_repeats_are_dropped_and_the_counter_may_wrap() -> None:
    ear = Ear()
    ear.listen(65_520, 20)
    ear.listen(65_520, 20)
    ear.wait(1)
    assert [length(sentence) for sentence in ear.sentences] == [0.4]


def test_extensions_and_padding_are_removed() -> None:
    ear = Ear()
    for number in range(1, 21):
        ear.time += 0.02
        ear.packet(seal(FRAME, number, OWNER_SOUND, extension=b"\1" * 8, pad=5), OPEN)
    ear.wait(1)
    assert [length(sentence) for sentence in ear.sentences] == [0.4]


def test_end_to_end_encryption_is_never_skipped() -> None:
    ear, dave = Ear(), FakeDave()

    def talk(first: int) -> None:
        for number in range(first, first + 20):
            ear.time += 0.02
            ear.packet(seal(b"locked" + FRAME, number, OWNER_SOUND), Keys(KEY, dave))
        ear.wait(1)

    dave.ready = False
    talk(1)
    dave.ready, dave.broken = True, True
    talk(30)
    assert ear.sentences == []
    dave.broken = False
    talk(60)
    assert [length(sentence) for sentence in ear.sentences] == [0.4]


def test_the_owner_is_recognised_by_the_key_if_discord_does_not_introduce_them() -> None:
    ear, dave = OwnerEarWithoutNames(), FakeDave()
    dave.broken = True  # Somebody else's packets do not open with the owner's key.
    ear.packet(seal(b"locked" + FRAME, 1, STRANGER_SOUND), Keys(KEY, dave))
    dave.broken = False
    ear.packet(seal(FRAME, 1, STRANGER_SOUND), OPEN)  # Without such keys, nobody is guessed.
    ear.wait(1)
    assert ear.voiced is None
    for number in range(1, 21):
        ear.time += 0.02
        ear.packet(seal(b"locked" + FRAME, number, OWNER_SOUND), Keys(KEY, dave))
    ear.wait(1)
    assert [length(sentence) for sentence in ear.sentences] == [0.4]


def test_speech_is_converted_for_discord() -> None:
    sound = CallSound(Audio(b"\1\2" * 24_000, 24_000))
    parts = list(iter(sound.read, b""))
    assert {len(part) for part in parts} == {Encoder.FRAME_SIZE}
    assert len(parts) == 50
    assert audioop.rms(parts[10], 2) > 0
