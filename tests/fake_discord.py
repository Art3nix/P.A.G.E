"""A stand-in for Discord: its web interface, its event connection and a voice server.

The real discord.py library connects to it, so the bot is tested without an account or a network.
Calls are encrypted end to end with the real library, as Discord requires.
"""

import asyncio
import json
import socket
import struct
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import nacl.secret
from aiohttp import WSMsgType, web
from fake_dave import FakeDave

OWNER, STRANGER, BOT = 1001, 1002, 1003
SERVER, TEXT, LOUNGE, OWNER_DM, STRANGER_DM = 2001, 2002, 2003, 3001, 3002
OWNER_SOUND, STRANGER_SOUND, BOT_SOUND = 11, 12, 13
KEY = bytes(range(32))
SILENCE = b"\xf8\xff\xfe"
TOKEN = "x" * 24 + ".fake01." + "y" * 30


def _json(data: object, status: int = 200) -> web.Response:
    # The library compares the content type exactly, so there must be no character set in it.
    kind = {"Content-Type": "application/json"}
    return web.Response(body=json.dumps(data).encode(), status=status, headers=kind)


def user(number: int) -> dict[str, Any]:
    names = {OWNER: "owner", STRANGER: "stranger", BOT: "page"}
    return {
        "id": str(number),
        "username": names[number],
        "discriminator": "0",
        "avatar": None,
        "bot": number == BOT,
    }


def member(number: int) -> dict[str, Any]:
    joined = "2030-01-01T00:00:00+00:00"
    person: dict[str, Any] = {"user": user(number), "joined_at": joined, "flags": 0}
    return person | {"roles": [], "deaf": False, "mute": False}


class FakeDiscord:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        """What the bot sent, each with the channel it went to."""
        self.presses: list[dict[str, Any]] = []
        self.said = bytearray()
        """What the owner heard from the bot in a call: the pieces of sound, one after the other."""
        self.introduces = False
        """Whether it says whose packets are whose already while the bot connects."""
        self.withholds_keys = False
        self.dave: FakeDave | None = None
        self.failing = False
        self.in_call: dict[int, int] = {}
        self.port = 0
        self._events: web.WebSocketResponse | None = None
        self._voice: web.WebSocketResponse | None = None
        self._sequence = 0
        self._next_id = 9000
        self._sound = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sound.bind(("127.0.0.1", 0))
        self._sound.setblocking(False)
        self._bot_address: tuple[str, int] | None = None
        self._packets = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def connected(self) -> bool:
        return self._events is not None

    # What a test does as a person

    async def write(
        self, text: str, author: int = OWNER, channel: int | None = None, number: int | None = None
    ) -> int:
        """Somebody writes a message: a direct one, or one on the server."""
        self._next_id += 1
        place = channel or (OWNER_DM if author == OWNER else STRANGER_DM)
        message = self._message(number or self._next_id, place, author, text)
        if place == TEXT:
            message |= {"guild_id": str(SERVER), "member": member(author)}
            if f"<@{BOT}>" in text:
                message["mentions"] = [user(BOT)]
        await self.event("MESSAGE_CREATE", message)
        return int(message["id"])

    async def press(self, label: str, presser: int = OWNER) -> None:
        """Somebody presses a button under the bot's last message."""
        message = next(item for item in reversed(self.sent) if item.get("components"))
        buttons = message["components"][0]["components"]
        button = next(item for item in buttons if item["label"] == label)
        self._next_id += 1
        await self.event(
            "INTERACTION_CREATE",
            {
                "id": str(self._next_id),
                "application_id": str(BOT),
                "type": 3,
                "token": "press",
                "version": 1,
                "user": user(presser),
                "channel_id": str(OWNER_DM),
                "channel": self._dm(OWNER_DM, presser),
                "message": self._message(5, OWNER_DM, BOT, "?"),
                "data": {"custom_id": button["custom_id"], "component_type": 2},
                "entitlements": [],
                "attachment_size_limit": 1,
            },
        )

    async def move(self, person: int, channel: int | None) -> None:
        """Somebody joins or leaves a voice channel."""
        if channel is None:
            self.in_call.pop(person, None)
        else:
            self.in_call[person] = channel
        await self.event("VOICE_STATE_UPDATE", self._voice_state(person, channel))

    async def announce(self, person: int, source: int) -> None:
        """Discord says whose sound packets carry a number."""
        assert self._voice is not None
        data = {"user_id": str(person), "ssrc": source, "speaking": 1}
        await self._voice.send_json({"op": 5, "d": data})

    def sound(self, frame: bytes, source: int) -> None:
        """One packet of somebody's voice reaches the bot."""
        assert self._bot_address is not None
        assert self.dave is not None
        # A stranger has another key, which the bot does not even need to know.
        frame = self.dave.lock(frame) if source == OWNER_SOUND else b"?" * 80
        self._packets += 1
        self._sound.sendto(seal(frame, self._packets, source), self._bot_address)

    async def event(self, name: str, data: dict[str, Any]) -> None:
        assert self._events is not None
        self._sequence += 1
        await self._events.send_json({"op": 0, "t": name, "s": self._sequence, "d": data})

    # The web interface

    async def _request(self, request: web.BaseRequest) -> web.Response:
        path, method = request.path, request.method
        if self.failing and method == "POST":
            return _json({"message": "no", "code": 0}, status=403)
        if path == "/users/@me":
            if request.headers["Authorization"] != f"Bot {TOKEN}":
                return _json({"message": "401", "code": 0}, status=401)
            return _json(user(BOT))
        if path == "/oauth2/applications/@me":
            app = {"id": str(BOT), "name": "page", "description": "", "icon": None, "flags": 0}
            app |= {"rpc_origins": None, "bot_public": False, "bot_require_code_grant": False}
            return _json(app | {"owner": user(OWNER), "verify_key": "", "team": None})
        if path in {"/gateway", "/gateway/bot"}:
            limit = {"total": 1, "remaining": 1, "reset_after": 0, "max_concurrency": 1}
            address = f"ws://127.0.0.1:{self.port}/events"
            return _json({"url": address, "shards": 1, "session_start_limit": limit})
        if path == f"/users/{OWNER}":
            return _json(user(OWNER))
        if path == "/users/@me/channels":
            return _json(self._dm(OWNER_DM, OWNER))
        if path.endswith("/messages") and method == "POST":
            channel = int(path.split("/")[2])
            body = await request.json()
            self.sent.append({**body, "channel": channel})
            self._next_id += 1
            sent = self._message(self._next_id, channel, BOT, body.get("content") or "")
            return _json(sent)
        if path.startswith("/interactions/"):
            self.presses.append(await request.json())
            return _json({"interaction": {"id": "1", "type": 3}})
        return _json({})  # Typing.

    # The event connection

    async def _serve_events(self, request: web.BaseRequest) -> web.WebSocketResponse:
        connection = web.WebSocketResponse()
        await connection.prepare(request)
        await connection.send_json({"op": 10, "d": {"heartbeat_interval": 45_000}})
        async for item in connection:
            if item.type is not WSMsgType.TEXT:
                continue
            message = json.loads(item.data)
            if message["op"] == 1:
                await connection.send_json({"op": 11})
            elif message["op"] == 2:
                self._events = connection
                await self._welcome()
            elif message["op"] == 4:
                await self._bot_moves(message["d"]["channel_id"])
        return connection

    async def _welcome(self) -> None:
        servers = [{"id": str(SERVER), "unavailable": True}]
        ready = {"v": 10, "user": user(BOT), "guilds": servers, "session_id": "s"}
        ready |= {"resume_gateway_url": f"ws://127.0.0.1:{self.port}/events", "shard": [0, 1]}
        await self.event("READY", ready | {"application": {"id": str(BOT), "flags": 0}})
        channels = [
            {"id": str(TEXT), "type": 0, "name": "general", "position": 0},
            {
                "id": str(LOUNGE),
                "type": 2,
                "name": "Lounge",
                "position": 1,
                "bitrate": 64000,
                "user_limit": 0,
            },
        ]
        states = [self._voice_state(person, place) for person, place in self.in_call.items()]
        server: dict[str, Any] = {
            "id": str(SERVER),
            "name": "Home",
            "owner_id": str(OWNER),
            "channels": [item | {"permission_overwrites": []} for item in channels],
            "roles": [{"id": str(SERVER), "name": "@everyone", "permissions": "0", "position": 0}],
            "members": [member(BOT)],
            "voice_states": states,
            "member_count": 3,
        }
        lists = ("emojis", "stickers", "features", "threads", "presences", "stage_instances")
        await self.event("GUILD_CREATE", server | {name: [] for name in lists})

    async def _bot_moves(self, channel: str | None) -> None:
        await self.move(BOT, int(channel) if channel else None)
        if channel:
            # The library adds "wss://" itself. The test removes the "s".
            data = {"token": "v", "guild_id": str(SERVER), "endpoint": f"127.0.0.1:{self.port}"}
            await self.event("VOICE_SERVER_UPDATE", data)

    # The voice server

    async def _serve_voice(self, request: web.BaseRequest) -> web.WebSocketResponse:
        connection = web.WebSocketResponse()
        await connection.prepare(request)
        self._voice = connection
        self.dave = FakeDave(LOUNGE, OWNER, BOT)
        await connection.send_json({"op": 8, "d": {"heartbeat_interval": 5000}})
        listening = asyncio.create_task(self._serve_sound())
        mode = "aead_xchacha20_poly1305_rtpsize"
        try:
            async for item in connection:
                if item.type is WSMsgType.BINARY and item.data[0] == 26 and not self.withholds_keys:
                    welcome = self.dave.welcome(item.data[1:])
                    await connection.send_bytes(struct.pack(">HBH", 2, 30, 7) + welcome)
                if item.type is not WSMsgType.TEXT:
                    continue
                message = json.loads(item.data)
                if message["op"] == 0:
                    ready = {"ssrc": BOT_SOUND, "ip": "127.0.0.1", "modes": [mode]}
                    ready["port"] = self._sound.getsockname()[1]
                    await connection.send_json({"op": 2, "d": ready})
                elif message["op"] == 1:
                    data = {"mode": mode, "secret_key": list(KEY), "dave_protocol_version": 1}
                    if self.introduces:
                        await self.announce(OWNER, OWNER_SOUND)
                    await connection.send_json({"op": 4, "d": data})
                    await connection.send_bytes(struct.pack(">HB", 1, 25) + self.dave.sender())
                elif message["op"] == 3:
                    await connection.send_json({"op": 6, "d": message["d"]})
                elif message["op"] == 23:
                    await connection.send_json({"op": 22, "d": message["d"]})
        finally:
            listening.cancel()
        return connection

    async def _serve_sound(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            data, address = await loop.sock_recvfrom(self._sound, 4096)
            if data[:2] == b"\0\x01":  # The bot asks for its own address.
                self._bot_address = address
                reply = bytearray(74)
                struct.pack_into(">HHI", reply, 0, 2, 70, BOT_SOUND)
                reply[8 : 8 + len(address[0])] = address[0].encode()
                struct.pack_into(">H", reply, 72, address[1])
                self._sound.sendto(bytes(reply), address)
            else:
                frame = unseal(data)
                if frame != SILENCE:
                    assert self.dave is not None
                    self.said += self.dave.unlock(frame)

    def _message(self, number: int, channel: int, author: int, text: str) -> dict[str, Any]:
        lists = ("mentions", "mention_roles", "attachments", "embeds", "components")
        empty: dict[str, Any] = {name: [] for name in lists}
        return empty | {
            "id": str(number),
            "channel_id": str(channel),
            "author": user(author),
            "content": text,
            "timestamp": "2030-01-01T00:00:00+00:00",
            "edited_timestamp": None,
            "tts": False,
            "mention_everyone": False,
            "pinned": False,
            "type": 0,
        }

    def _dm(self, channel: int, person: int) -> dict[str, Any]:
        people = [user(person)]
        return {"id": str(channel), "type": 1, "recipients": people, "last_message_id": None}

    def _voice_state(self, person: int, channel: int | None) -> dict[str, Any]:
        flags = ("deaf", "mute", "self_deaf", "self_mute", "self_video", "suppress")
        return dict.fromkeys(flags, False) | {
            "guild_id": str(SERVER),
            "channel_id": str(channel) if channel else None,
            "user_id": str(person),
            "member": member(person),
            "session_id": "s",
            "request_to_speak_timestamp": None,
        }

    def handler(self) -> Callable[[web.BaseRequest], Awaitable[web.StreamResponse]]:
        async def handle(request: web.BaseRequest) -> web.StreamResponse:
            if request.headers.get("Upgrade", "").lower() == "websocket":
                if request.path.startswith("/events"):
                    return await self._serve_events(request)
                return await self._serve_voice(request)
            return await self._request(request)

        return handle

    def close(self) -> None:
        self._sound.close()


def seal(frame: bytes, count: int, source: int, *, extension: bytes = b"", pad: int = 0) -> bytes:
    """Build a sound packet the way Discord does."""
    first = 0x80 | (0x10 if extension else 0) | (0x20 if pad else 0)
    header = struct.pack(">BBHII", first, 120, count % 65536, count * 960, source)
    if extension:
        header += b"\xbe\xde" + struct.pack(">H", len(extension) // 4)
    padding = bytes(pad - 1) + bytes([pad]) if pad else b""
    counter = struct.pack(">I", count)
    box = nacl.secret.Aead(KEY)
    sealed = box.encrypt(extension + frame + padding, header, counter.ljust(24, b"\0"))
    return header + sealed.ciphertext + counter


def unseal(packet: bytes) -> bytes:
    """Open a sound packet of the bot, as Discord does. Any end-to-end encryption stays."""
    header, sealed, counter = packet[:12], packet[12:-4], packet[-4:]
    return nacl.secret.Aead(KEY).decrypt(sealed, header, counter.ljust(24, b"\0"))


@asynccontextmanager
async def running() -> AsyncGenerator[FakeDiscord]:
    fake = FakeDiscord()
    runner = web.ServerRunner(web.Server(fake.handler()), shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    fake.port = runner.addresses[0][1]
    try:
        yield fake
    finally:
        await runner.cleanup()
        fake.close()
