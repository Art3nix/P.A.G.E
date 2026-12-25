"""The part of Discord in the end-to-end encryption of a call, and the owner's side of it.

Everybody in a call uses the real `davey` library. Discord's voice server only announces who joins,
in messages of the MLS standard (RFC 9420) that it signs. This writes such messages by hand.
"""

import struct

import davey
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

MLS, PUBLIC_MESSAGE, BASIC, ADD = 1, 1, 1, 1
EXTERNAL_SENDER, PROPOSAL = 2, 2


def _sized(data: bytes) -> bytes:
    """Data with its length in front, as MLS writes it."""
    if len(data) < 64:
        return bytes([len(data)]) + data
    return struct.pack(">H", 0x4000 | len(data)) + data


class FakeDave:
    """One encrypted call between the owner and the bot."""

    def __init__(self, channel: int, owner: int, bot: int) -> None:
        self._channel = channel
        self._bot = bot
        self._key = ec.generate_private_key(ec.SECP256R1())
        self._owner = davey.DaveSession(davey.DAVE_PROTOCOL_VERSION, owner, channel)
        self._owner.set_external_sender(self.sender())
        self._owner.get_serialized_key_package()

    def sender(self) -> bytes:
        """Who signs the announcements."""
        point = self._key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        return _sized(point) + struct.pack(">H", BASIC) + _sized(b"server")

    def welcome(self, key_package: bytes) -> bytes:
        """Let the bot into the group. Returns the message that gives it the keys."""
        content = _sized(struct.pack(">Q", self._channel))
        content += struct.pack(">QBI", 0, EXTERNAL_SENDER, 0) + _sized(b"")
        content += struct.pack(">BH", PROPOSAL, ADD) + key_package
        message = struct.pack(">HH", MLS, PUBLIC_MESSAGE) + content
        signed = _sized(b"MLS 1.0 FramedContentTBS") + _sized(message)
        message += _sized(self._key.sign(signed, ec.ECDSA(hashes.SHA256())))
        result = self._owner.process_proposals(davey.ProposalsOperationType.append, _sized(message))
        assert result is not None
        assert result.welcome is not None
        self._owner.process_commit(result.commit)
        return result.welcome

    def lock(self, frame: bytes) -> bytes:
        """What the owner's app does with a piece of sound."""
        return self._owner.encrypt_opus(frame)

    def unlock(self, frame: bytes) -> bytes:
        """What the owner's app does with the bot's sound. Fails if it is not encrypted."""
        return self._owner.decrypt(self._bot, davey.MediaType.audio, frame)
