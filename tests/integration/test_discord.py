"""The bot with the real discord.py library, connected to a stand-in for Discord."""

import asyncio
import audioop
import math
import os
import signal
import struct
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Any

import discord
import pytest
from discord.gateway import DiscordWebSocket
from discord.http import HTTPClient, Route
from discord.opus import Encoder
from fake_discord import (
    BOT,
    LOUNGE,
    OWNER,
    OWNER_SOUND,
    SERVER,
    STRANGER,
    STRANGER_SOUND,
    TEXT,
    TOKEN,
    FakeDiscord,
    running,
)
from fake_ollama import MODEL, FakeOllama, Reply, Request, call, text
from fake_ollama import running as running_model
from fakes import FakeClock
from yarl import URL

from page.adapters import cli
from page.adapters.discord import bot as bot_module
from page.adapters.discord.access import save_token
from page.adapters.discord.bot import Bot, CallLink
from page.adapters.discord.conversation import Answer, Conversation, run_now
from page.adapters.discord.voice import ListeningClient
from page.adapters.models.ollama import OllamaProvider
from page.app import with_call
from page.core.chat import Chat
from page.core.config import Settings
from page.core.instant import InstantRoute
from page.core.modules import Modules
from page.core.ports import Audio
from page.core.provider import ModelProvider
from page.core.router import Router
from page.core.runner import ToolRunner


class FakeSpeech:
    def __init__(self) -> None:
        self.next: str | Exception = "how much time is left"
        self.heard: list[Audio] = []
        self.spoken: list[str] = []
        self.lasts = 0.2
        """How many seconds each answer takes to say."""

    def transcribe(self, audio: Audio) -> str:
        self.heard.append(audio)
        if isinstance(self.next, Exception):
            raise self.next
        return self.next

    def speak(self, text: str) -> Audio:
        self.spoken.append(text)
        return tone(self.lasts, 24_000)


def tone(seconds: float, rate: int) -> Audio:
    count = int(seconds * rate)
    wave = (int(9000 * math.sin(2 * math.pi * 440 * index / rate)) for index in range(count))
    return Audio(struct.pack(f"<{count}h", *wave), rate)


class Talk:
    def __init__(self, server: FakeDiscord, modules: Modules, speech: FakeSpeech) -> None:
        self.server = server
        self.modules = modules
        self.speech = speech
        self.link = CallLink()
        self.asked: list[tuple[str, bool]] = []
        """What reached the chat, and whether it interrupted an answer."""
        self.pauses = 0
        self.plays = 0

    def bot(self) -> Bot:
        assert self.link.bot is not None
        return self.link.bot

    def call(self) -> ListeningClient:
        call = self.bot().voice_clients[0]
        assert isinstance(call, ListeningClient)
        return call

    def watch(self, monkeypatch: pytest.MonkeyPatch, conversation: Conversation) -> None:
        ask, pause, play = conversation.ask, ListeningClient.pause, ListeningClient.play

        def asked(text: str, key: str, *, interrupts: bool = False) -> Answer:
            self.asked.append((text, interrupts))
            return ask(text, key, interrupts=interrupts)

        def paused(call: ListeningClient) -> None:
            self.pauses += 1
            pause(call)

        def played(call: ListeningClient, source: discord.AudioSource, **options: Any) -> None:
            self.plays += 1
            play(call, source, **options)

        monkeypatch.setattr(conversation, "ask", asked)
        monkeypatch.setattr(ListeningClient, "pause", paused)
        monkeypatch.setattr(ListeningClient, "play", played)

    def texts(self) -> list[str]:
        return [item["content"] for item in self.server.sent]

    async def until(self, ready: Callable[[], object]) -> None:
        async with asyncio.timeout(5):
            while not ready():
                await asyncio.sleep(0.01)

    async def answers(self, count: int = 1) -> list[str]:
        """Wait for this many messages from the bot, and take them."""
        await self.until(lambda: len(self.server.sent) >= count)
        taken = self.texts()
        self.server.sent.clear()
        return taken

    async def talk(
        self, person: int, source: int, *, introduced: bool = False, seconds: float = 0.5
    ) -> None:
        """Somebody speaks for a moment in the call."""
        if not introduced:
            await self.server.announce(person, source)
        await asyncio.sleep(0.05)
        encoder = Encoder()
        sound = audioop.tostereo(tone(seconds, 48_000).samples, 2, 1, 1)
        size = Encoder.FRAME_SIZE
        for start in range(0, len(sound), size):
            frame = encoder.encode(sound[start : start + size], Encoder.SAMPLES_PER_FRAME)
            self.server.sound(frame, source)
            await asyncio.sleep(0.005)


@asynccontextmanager
async def connected(
    folder: Path,
    clock: FakeClock,
    local: ModelProvider | None = None,
    cloud: ModelProvider | None = None,
    room: int = 0,
) -> AsyncGenerator[Talk]:
    speech = FakeSpeech()
    settings = Settings(
        data_dir=folder,
        discord_owner_id=OWNER,
        discord_server_id=SERVER,
        discord_call_room_id=room,
    )
    link = CallLink()
    modules = Modules(settings, clock, with_call(link))
    modules.migrate()
    runner = ToolRunner(modules)
    router = Router(modules.database, clock, local, cloud)
    chat = Chat(modules, runner, InstantRoute(modules, runner), router, start=run_now)
    async with running() as server:
        talk = Talk(server, modules, speech)
        talk.link = link
        Route.BASE = server.url
        DiscordWebSocket.DEFAULT_GATEWAY = URL(f"{server.url.replace('http', 'ws')}/events")
        conversation = Conversation(modules, chat)
        with pytest.MonkeyPatch.context() as patch:
            talk.watch(patch, conversation)
            async with Bot(modules, conversation, speech) as bot:
                link.bot = bot
                task = asyncio.create_task(bot.start(TOKEN))
                await talk.until(lambda: bot.is_ready() or task.done())
                yield talk
            await task


@pytest.fixture(autouse=True)
def quick_and_local(monkeypatch: pytest.MonkeyPatch) -> None:
    """No waiting, and voice without TLS, which the stand-in does not have."""
    connect = HTTPClient.ws_connect

    async def plain(self: HTTPClient, url: object, **options: Any) -> object:
        return await connect(self, str(url).replace("wss://127.0.0.1", "ws://127.0.0.1"), **options)

    monkeypatch.setattr(HTTPClient, "ws_connect", plain)
    monkeypatch.setattr(Route, "BASE", Route.BASE)
    monkeypatch.setattr(DiscordWebSocket, "DEFAULT_GATEWAY", DiscordWebSocket.DEFAULT_GATEWAY)
    monkeypatch.setattr(bot_module, "LOOK_SECONDS", 0.05)


@contextmanager
def server_in_background() -> Generator[FakeDiscord]:
    """For the command itself, which needs the main thread."""
    loop = asyncio.new_event_loop()
    thread = Thread(target=loop.run_forever, daemon=True)
    thread.start()
    context = running()
    server = asyncio.run_coroutine_threadsafe(context.__aenter__(), loop).result(5)
    Route.BASE = server.url
    DiscordWebSocket.DEFAULT_GATEWAY = URL(f"{server.url.replace('http', 'ws')}/events")
    try:
        yield server
    finally:
        asyncio.run_coroutine_threadsafe(context.__aexit__(None, None, None), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)
        loop.close()


def run(work: Awaitable[None]) -> None:
    async def main() -> None:
        async with asyncio.timeout(20):
            await work

    asyncio.run(main())


def test_only_the_owner_gets_answers(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock) as talk:
            await talk.server.write("focus on tea for 5 minutes", author=STRANGER)
            await talk.server.write(f"<@{BOT}> focus on tea", author=STRANGER, channel=TEXT)
            await talk.server.write("focus on tea", channel=TEXT)  # Not addressed to the bot.
            await talk.server.write("focus on tea for 5 minutes", number=77)
            await talk.server.write("focus on tea for 5 minutes", number=77)  # Sent again.
            assert await talk.answers() == ["Focusing on tea for 5 minutes."]
            await talk.server.write(f"<@{BOT}> how much time is left", channel=TEXT)
            await talk.until(lambda: talk.server.sent)
            assert [item["channel"] for item in talk.server.sent] == [TEXT]
            assert await talk.answers() == ["5 minutes left on tea."]
            assert len(talk.modules.outbox.undelivered("discord")) == 0

    run(work())


def test_a_delete_waits_for_the_owners_button(tmp_path: Path, clock: FakeClock) -> None:
    replies: list[Reply] = []

    def brain(request: Request) -> Reply:
        del request
        return replies.pop(0)

    async def work(fake: FakeOllama) -> None:
        async with connected(tmp_path, clock, OllamaProvider(fake.url, MODEL)) as talk:
            await talk.server.write("focus on *tea* for 5 minutes")
            await talk.answers()
            for label, said in (("Cancel", "Kept."), ("Approve", "Deleted.")):
                replies[:] = [call(("focus_delete", {"session_id": 1})), text(said)]
                await talk.server.write("please get rid of that one")
                await talk.until(lambda: any(i.get("components") for i in talk.server.sent))
                assert "needs your approval" in talk.texts()[-1]
                assert "\\*tea\\*" in talk.texts()[-1]
                await talk.server.write("yes", author=STRANGER)
                await talk.server.press(label, presser=STRANGER)
                await asyncio.sleep(0.1)
                assert talk.server.presses == []
                await talk.server.press(label)
                await talk.until(lambda said=said: f"{said}\n-# local, stand-in" in talk.texts())
                assert talk.server.presses.pop()["data"]["components"] == []
                talk.server.sent.clear()
            await talk.server.write("how much did I focus today")
            assert await talk.answers() == ["No focus sessions today yet."]

    with running_model(FakeOllama(brain)) as fake:
        run(work(fake))


def test_private_keeps_the_cloud_out(tmp_path: Path, clock: FakeClock) -> None:
    def brain(request: Request) -> Reply:
        del request
        return text("Hello.")

    async def work(fake: FakeOllama) -> None:
        # The stand-in plays the cloud model here, and there is no local one.
        cloud = OllamaProvider(fake.url, MODEL)
        async with connected(tmp_path, clock, cloud=cloud) as talk:
            await talk.server.write("Private on.")
            assert (await talk.answers())[0].startswith("Private is on.")
            await talk.server.write("how are you")
            await talk.answers()
            assert fake.requests == []
            await talk.server.write("turn off private mode")
            assert await talk.answers() == ["Private is off."]
            await talk.server.write("hello there")
            assert (await talk.answers())[0].startswith("Hello.")
            assert "how are you" not in str(fake.requests)

    with running_model(FakeOllama(brain)) as fake:
        run(work(fake))


def test_notices_arrive_once_and_survive_a_failure(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock) as talk:
            talk.server.failing = True
            talk.modules.outbox.add("focus", "Drink some water", "a")
            await asyncio.sleep(0.2)
            talk.server.failing = False
            assert await talk.answers() == ["Drink some water"]
            await asyncio.sleep(0.2)
            assert talk.server.sent == []

    run(work())


def test_a_call_with_the_owner(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock) as talk:
            server, speech = talk.server, talk.speech
            await server.write("join me")
            assert await talk.answers() == ["Join a voice channel first, then ask me again."]

            await server.move(OWNER, LOUNGE)
            await server.write("join me")
            assert await talk.answers() == ["I'm in Lounge. Go ahead, I'm listening."]
            assert talk.link.channel() == "Lounge"

            # Alone with the owner: every sentence counts, and the answer is spoken as well.
            await talk.talk(OWNER, OWNER_SOUND)
            assert await talk.answers(2) == [
                "> You said: how much time is left",
                "No focus session is open.",
            ]
            await talk.until(lambda: len(server.said) > 1000)
            assert speech.spoken == ["No focus session is open."]
            assert 0.4 < len(speech.heard[0].samples) / 2 / speech.heard[0].rate < 0.6
            assert audioop.rms(speech.heard[0].samples, 2) > 3000

            # With somebody else: they are not heard, the name is needed, and nothing is spoken.
            await server.move(STRANGER, LOUNGE)
            await talk.talk(STRANGER, STRANGER_SOUND)
            await asyncio.sleep(1)
            assert len(speech.heard) == 1
            await talk.talk(OWNER, OWNER_SOUND)
            await talk.until(lambda: len(speech.heard) == 2)
            speech.next = "Hey Page, how much time is left?"
            await talk.talk(OWNER, OWNER_SOUND)
            assert await talk.answers(2) == [
                "> You said: how much time is left?",
                "No focus session is open.",
            ]
            assert len(speech.spoken) == 1

            await server.move(OWNER, None)
            await talk.until(lambda: BOT not in server.in_call)
            await talk.until(lambda: talk.link.channel() is None)

    run(work())


def test_a_cough_does_not_stop_the_answer(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            server, speech = talk.server, talk.speech
            speech.lasts = 3
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: server.said)
            speech.next = "Yeah."
            await talk.talk(OWNER, OWNER_SOUND)
            await talk.until(lambda: speech.heard)
            await asyncio.sleep(2.5)
            # All of it was said, and nothing was asked.
            assert speech.spoken == ["I'm listening."]
            assert server.sent == []
            assert talk.call().is_playing() is False
            assert talk.pauses == 0

    run(work())


def test_a_few_words_stop_the_answer_and_are_answered(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            server, speech = talk.server, talk.speech
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: speech.spoken == ["I'm listening."])
            speech.lasts = 10
            await talk.talk(OWNER, OWNER_SOUND)
            assert len(await talk.answers(2)) == 2
            await talk.until(talk.call().is_playing)

            speech.next = "and what about tomorrow"
            speaking = asyncio.create_task(talk.talk(OWNER, OWNER_SOUND, seconds=3))
            await talk.until(talk.call().is_paused)  # Before the sentence is over.
            assert not speaking.done()
            await speaking
            written = await talk.answers(2)
            assert written[0] == "> You said: and what about tomorrow"
            assert talk.asked[-1] == ("and what about tomorrow", True)

            # A plain "stop" is silence, and no question.
            await talk.until(talk.call().is_playing)
            server.sent.clear()
            speech.next = "Stop."
            await talk.talk(OWNER, OWNER_SOUND)
            await talk.until(lambda: not talk.call().is_playing())
            await asyncio.sleep(0.3)
            assert server.sent == []
            assert len(talk.asked) == 2

    run(work())


def test_what_turns_out_to_be_its_own_voice_leaves_nothing_out(
    tmp_path: Path, clock: FakeClock
) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            server, speech = talk.server, talk.speech
            speech.lasts = 3
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: server.said)
            speech.next = "some words it misheard"
            speaking = asyncio.create_task(talk.talk(OWNER, OWNER_SOUND, seconds=3))
            await talk.until(talk.call().is_paused)
            speech.next = "I'm listening."
            await speaking
            await talk.until(talk.call().is_playing)
            await talk.until(lambda: not talk.call().is_playing())
            assert speech.spoken == ["I'm listening."]
            assert server.sent == []

    run(work())


def test_it_does_not_answer_the_end_of_its_own_voice(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            server, speech = talk.server, talk.speech
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: server.said)
            await talk.until(lambda: not talk.call().is_playing())
            speech.next = "focus on tea for five minutes"
            talk.bot()._saying = "Focus on tea for five minutes."  # pyright: ignore[reportPrivateUsage]
            await talk.talk(OWNER, OWNER_SOUND)  # It began while the greeting was not quite over.
            await talk.until(lambda: len(speech.heard) == 1)
            await asyncio.sleep(0.2)
            assert talk.asked == []
            await asyncio.sleep(1)
            await talk.talk(OWNER, OWNER_SOUND)
            await talk.answers(2)
            assert len(talk.asked) == 1

    run(work())


def test_who_goes_on_speaking_gets_one_answer_to_both(tmp_path: Path, clock: FakeClock) -> None:
    """The owner adds something while P.A.G.E still thinks about the first sentence."""
    more = Event()

    def brain(request: Request) -> Reply:
        if "and the plans" not in str(request["messages"][-1]):
            more.wait(5)
        return text("Both noted down for you.")

    async def work(fake: FakeOllama) -> None:
        async with connected(tmp_path, clock, OllamaProvider(fake.url, MODEL), room=LOUNGE) as talk:
            server, speech = talk.server, talk.speech
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: speech.spoken == ["I'm listening."])
            await asyncio.sleep(0.4)
            speech.next = "what should I bring to the garden"
            await talk.talk(OWNER, OWNER_SOUND)
            await talk.until(lambda: len(talk.asked) == 1)
            speech.next = "and the plans"
            await talk.talk(OWNER, OWNER_SOUND)
            await talk.until(lambda: "> You said: and the plans" in talk.texts())
            more.set()
            await talk.until(lambda: len(speech.spoken) == 3)
            await asyncio.sleep(0.2)
            assert talk.asked[-1] == ("and the plans", True)
            assert "interrupted your answer" in str(fake.requests[-1]["messages"][0])
            assert talk.plays == 2, "the greeting, and one answer"

    with running_model(FakeOllama(brain)) as fake:
        run(work(fake))


def test_speech_without_words_is_not_met_with_silence(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            server, speech = talk.server, talk.speech
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: speech.spoken == ["I'm listening."])
            speech.next = ""
            await talk.talk(OWNER, OWNER_SOUND)  # Too short: it could be a cough.
            await talk.until(lambda: len(speech.heard) == 1)
            await talk.talk(OWNER, OWNER_SOUND, seconds=2.5)
            await talk.until(lambda: len(speech.spoken) == 2)
            assert "did not catch that" in speech.spoken[1]
            speech.next = RuntimeError("a broken model")
            await talk.talk(OWNER, OWNER_SOUND)
            await talk.until(lambda: len(speech.spoken) == 3)
            assert "could not listen" in speech.spoken[2]
            assert server.sent == []

    run(work())


@pytest.mark.parametrize("introduces", [True, False])
def test_the_owner_is_heard_however_discord_introduces_them(
    tmp_path: Path, clock: FakeClock, introduces: bool
) -> None:
    """Discord may say whose packets are whose while the bot connects, or not at all."""

    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            talk.server.introduces = introduces
            await talk.server.move(OWNER, LOUNGE)
            await talk.until(lambda: talk.speech.spoken == ["I'm listening."])
            await talk.until(lambda: len(talk.server.said) > 1000)
            await talk.talk(OWNER, OWNER_SOUND, introduced=True)
            assert await talk.answers(2) == [
                "> You said: how much time is left",
                "No focus session is open.",
            ]

    run(work())


def test_a_call_without_keys_is_reported(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bot_module, "KEYS_SECONDS", 0.2)

    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            talk.server.withholds_keys = True
            await talk.server.move(OWNER, LOUNGE)
            [problem] = await talk.answers()
            assert "encryption did not start" in problem
            await talk.until(lambda: BOT not in talk.server.in_call)

    run(work())


def test_a_missing_sound_library_is_reported(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing() -> str:
        raise discord.opus.OpusNotLoaded

    monkeypatch.setattr(Encoder, "get_opus_version", missing)

    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            await talk.server.move(OWNER, LOUNGE)
            [problem] = await talk.answers()
            assert "libopus0" in problem
            assert BOT not in talk.server.in_call

    run(work())


RING = f"📞 I'm calling you. Join me: https://discord.com/channels/{SERVER}/{LOUNGE}"


def test_entering_the_call_room_is_a_call(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            server, speech = talk.server, talk.speech
            await server.move(STRANGER, LOUNGE)
            await asyncio.sleep(0.2)
            assert BOT not in server.in_call
            await server.move(STRANGER, None)

            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: speech.spoken == ["I'm listening."])
            assert talk.link.channel() == "Lounge"
            assert server.sent == []

            # Urgent news during the call is said at once. Other news is only written.
            outbox = talk.modules.outbox
            outbox.add("focus", "Drink some water", "a")
            outbox.add("focus", "The tea is burning.", "b", urgent=True)
            assert await talk.answers(2) == ["Drink some water", "The tea is burning."]
            await talk.until(lambda: len(speech.spoken) == 2)
            assert speech.spoken[1] == "The tea is burning."

            # Hanging up while staying in the channel lasts.
            await server.write("hang up")
            assert await talk.answers() == ["I left the call."]
            await server.move(OWNER, LOUNGE)  # Such as muting: not a new call.
            await asyncio.sleep(0.2)
            assert BOT not in server.in_call

    run(work())


def test_urgent_news_calls_the_owner(
    tmp_path: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bot_module, "RING_SECONDS", 0.1)

    async def work() -> None:
        async with connected(tmp_path, clock, room=LOUNGE) as talk:
            server, speech, outbox = talk.server, talk.speech, talk.modules.outbox
            outbox.add("focus", "The tea is burning.", "a", urgent=True)
            assert await talk.answers(4) == ["The tea is burning.", RING, RING, RING]
            await asyncio.sleep(0.3)
            assert server.sent == []  # It gives up.

            # The owner picks up late, but not too late.
            clock.advance(timedelta(minutes=5))
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: speech.spoken)
            assert speech.spoken == ["The tea is burning."]
            await server.move(OWNER, None)
            await talk.until(lambda: BOT not in server.in_call)

            # Any message from the owner ends the ringing.
            monkeypatch.setattr(bot_module, "RING_SECONDS", 0.4)
            await server.write("call me")
            assert await talk.answers(3) == [
                "I'm calling you on Discord.",
                "You asked me to call you.",
                RING,
            ]
            await server.write("how much time is left")
            assert await talk.answers() == ["No focus session is open."]
            await asyncio.sleep(0.6)
            assert server.sent == []

            # Old news is not worth a call.
            clock.advance(timedelta(minutes=20))
            await server.move(OWNER, LOUNGE)
            await talk.until(lambda: len(speech.spoken) == 2)
            assert speech.spoken[1] == "I'm listening."

    run(work())


def test_without_a_call_room_nothing_rings(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock) as talk:
            talk.modules.outbox.add("focus", "The tea is burning.", "a", urgent=True)
            assert await talk.answers() == ["The tea is burning."]
            await talk.server.move(OWNER, LOUNGE)
            await asyncio.sleep(0.2)
            assert talk.server.sent == []
            assert BOT not in talk.server.in_call

    run(work())


def test_a_wrong_call_room_is_reported(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock, room=TEXT) as talk:
            talk.modules.outbox.add("focus", "The tea is burning.", "a", urgent=True)
            _, problem = await talk.answers(2)
            assert "PAGE_DISCORD_CALL_ROOM_ID" in problem

    run(work())


def test_switching_the_module_off_disconnects(tmp_path: Path, clock: FakeClock) -> None:
    async def work() -> None:
        async with connected(tmp_path, clock) as talk:
            bot = talk.link.bot
            assert isinstance(bot, discord.Client)
            talk.modules.switch("discord", on=False)
            await talk.until(bot.is_closed)

    run(work())


def test_the_command_connects_and_stops_cleanly(
    tmp_path: Path, clock: FakeClock, capsys: pytest.CaptureFixture[str]
) -> None:
    environ = {"PAGE_DATA_DIR": str(tmp_path / "data")}
    owner = {"PAGE_DISCORD_OWNER_ID": str(OWNER), "PAGE_DISCORD_SERVER_ID": str(SERVER)}

    assert cli.run(["migrate"], environ, clock) == 0
    assert cli.run(["discord"], environ, clock) == 1
    assert "--set-token" in capsys.readouterr().err
    save_token(tmp_path / "data", TOKEN)
    assert cli.run(["discord"], environ, clock) == 1
    assert "PAGE_DISCORD_OWNER_ID" in capsys.readouterr().err

    with server_in_background() as server:

        def stop_when_connected() -> None:
            deadline = time.monotonic() + 10
            while not server.connected and time.monotonic() < deadline:
                time.sleep(0.05)
            os.kill(os.getpid(), signal.SIGTERM)

        stopper = Thread(target=stop_when_connected)
        stopper.start()
        assert cli.run(["discord"], environ | owner, clock) == 0
        stopper.join()
        assert server.connected
        assert "No voice" in capsys.readouterr().out

        save_token(tmp_path / "data", TOKEN.replace("x", "z"))
        assert cli.run(["discord"], environ | owner, clock) == 1
        assert "refused the bot token" in capsys.readouterr().err
