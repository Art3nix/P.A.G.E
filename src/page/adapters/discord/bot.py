"""The Discord bot. It answers one person, in direct messages, when mentioned, and in a voice call.

It connects outwards to Discord, so no port is open. Everything that the owner writes or says goes
through the same chat as on the web page, one message at a time. The slow work runs in threads, so
the connection stays alive while a model thinks.
"""

import asyncio
import contextlib
import signal
import uuid
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import timedelta

import aiohttp
import discord

from page.adapters.discord.conversation import Answer, Conversation, run_now
from page.adapters.discord.text import LONGEST_MESSAGE, literally
from page.adapters.discord.voice import PAUSE_SECONDS, CallSound, ListeningClient, OwnerEar
from page.adapters.speech.text import (
    FEW_WORDS_SECONDS,
    LATEST_SECONDS,
    WORTH_ASKING_SECONDS,
    addressed,
    for_speech,
    is_echo,
    split_message,
    talks_over,
    wants_quiet,
)
from page.core.chat import MAX_MESSAGE, Approval, Chat, Line, Who
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.logging import log_failure, logged_action
from page.core.modules import Modules, State
from page.core.outbox import Notice
from page.core.ports import Audio, Speech
from page.core.router import Router
from page.core.runner import ToolRunner
from page.core.transcript import StoredTranscript

CHANNEL = "discord"
"""The name of this channel in the outbox, and of the module that switches the bot on and off."""
LOOK_SECONDS = 5
"""How often it looks for messages to deliver, and whether the module is still on."""
ANSWER_SECONDS = 15 * 60
"""When it gives up on an answer. The model has shorter limits of its own."""
CALL_SECONDS = 30
RINGS = 3
"""How many messages one call sends, unless the owner reacts sooner."""
RING_SECONDS = 60
FRESH = timedelta(minutes=15)
"""An urgent message older than this is not worth a call any more."""
KEYS_SECONDS = 5
"""How long to wait in a new call for the keys of its end-to-end encryption."""
_APPROVE, _REFUSE = "page:approve:", "page:refuse:"
_NO_MENTIONS = discord.AllowedMentions.none()

type _Place = discord.abc.Messageable


@dataclass(frozen=True)
class _Question:
    text: str
    key: str
    place: _Place
    spoken: bool = False
    interrupts: bool = False
    """Whether the owner said it before the answer to the last one was over."""


@dataclass(frozen=True)
class _Decision:
    approval_id: str
    approved: bool
    place: _Place


class CallLink:
    """Lets the discord module use the bot's call, from any thread. Implements `VoiceCall`."""

    def __init__(self) -> None:
        self.bot: Bot | None = None

    def join(self) -> str:
        return self._wait(lambda bot: bot.join_owner())

    def leave(self) -> None:
        self._wait(lambda bot: bot.leave_call())

    def channel(self) -> str | None:
        return self.bot.call_name() if self.bot else None

    def _wait[Result](self, work: Callable[["Bot"], Coroutine[object, object, Result]]) -> Result:
        bot = self.bot
        if bot is None or bot.is_closed():
            raise PageError("discord_offline", "I'm not connected to Discord right now.")
        future = asyncio.run_coroutine_threadsafe(work(bot), bot.loop)
        try:
            return future.result(CALL_SECONDS)
        except TimeoutError:
            future.cancel()
            raise PageError("call_failed", "Discord did not answer in time.") from None


class Bot(discord.Client):
    """One connection to Discord. It closes itself when the discord module is switched off."""

    def __init__(self, modules: Modules, conversation: Conversation, speech: Speech | None) -> None:
        # Direct messages and mentions arrive with their text without the "message content" intent.
        intents = discord.Intents.none()
        intents.guilds = intents.voice_states = True
        intents.dm_messages = intents.guild_messages = True
        super().__init__(
            intents=intents,
            allowed_mentions=_NO_MENTIONS,
            max_messages=None,
            enable_debug_events=False,
        )
        self._modules = modules
        self._conversation = conversation
        self._speech = speech
        self._owner_id = modules.settings.discord_owner_id
        self._server_id = modules.settings.discord_server_id
        self._room_id = modules.settings.discord_call_room_id
        self._work: asyncio.Queue[_Question | _Decision] = asyncio.Queue()
        self._sounds: asyncio.Queue[Audio] = asyncio.Queue()
        self._seen: deque[int] = deque(maxlen=200)
        self._tasks: list[asyncio.Task[None]] = []
        self._busy = False
        self._saying = ""
        """What P.A.G.E is saying in the call, or said last."""
        self._saying_reply = False
        """Whether that is the answer to something that the owner said."""
        self._spoke_until = 0.0
        """When that was over."""
        self._replying = False
        """Whether such an answer is being made."""
        self._understanding = False
        """Whether a sentence of the owner is being turned into text."""
        self._spoken_waiting = 0
        """How many spoken questions are in the queue."""
        self._joining = asyncio.Lock()
        self._to_say: list[Notice] = []
        """Urgent messages to say as soon as the owner picks up."""
        self._rings_left = 0
        self._next_ring = 0.0

    # Connection

    async def setup_hook(self) -> None:
        for name, step in (
            ("answer", self._answer_next),
            ("listen", self._listen_next),
            ("look", self._look),
            ("tick", self._tick),
            ("interruption", self._notice_interruption),
        ):
            self._tasks.append(asyncio.create_task(self._repeat(name, step)))

    async def close(self) -> None:
        for task in self._tasks:
            # Cancelling the task that is closing the bot would stop it halfway.
            if task is not asyncio.current_task():
                task.cancel()
        self._conversation.stop()
        with contextlib.suppress(Exception):
            await self.leave_call()
        await super().close()

    async def on_error(self, event_method: str, /, *_: object, **__: object) -> None:
        log_failure("discord.event", event_method)

    async def _repeat(self, name: str, step: Callable[[], Coroutine[object, object, None]]) -> None:
        """Do a step again and again. One that fails does not end the bot."""
        while True:
            try:
                await step()
            except Exception as error:
                # The type only: exception text can contain private data.
                log_failure(f"discord.{name}", type(error).__name__)
                await asyncio.sleep(1)

    # Messages

    async def on_message(self, message: discord.Message) -> None:
        if message.author.id != self._owner_id or message.id in self._seen:
            return
        if message.type not in {discord.MessageType.default, discord.MessageType.reply}:
            return
        text = message.content
        if message.guild is not None:
            me = self.user
            if message.guild.id != self._server_id or me is None:
                return
            if not any(user.id == me.id for user in message.mentions):
                return
            text = text.replace(f"<@{me.id}>", "").replace(f"<@!{me.id}>", "")
        self._seen.append(message.id)
        self._rings_left = 0  # The owner has seen it.
        text = text.strip()
        if not text:
            await self._send(message.channel, "I can only read text messages.")
        elif len(text) > MAX_MESSAGE:
            await self._send(message.channel, f"Please stay below {MAX_MESSAGE} characters.")
        else:
            self._take(_Question(text, f"discord-{message.id}", message.channel))

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """A press of Approve or Cancel."""
        pressed = str((interaction.data or {}).get("custom_id", ""))
        if interaction.user.id != self._owner_id:
            return
        for prefix, approved in ((_APPROVE, True), (_REFUSE, False)):
            place = interaction.channel
            if pressed.startswith(prefix) and isinstance(place, discord.abc.Messageable):
                await interaction.response.edit_message(view=None)
                self._work.put_nowait(_Decision(pressed.removeprefix(prefix), approved, place))

    def _take(self, question: _Question) -> None:
        """Queue a question. "Stop" does not wait for its turn."""
        if question.text.lower().strip(" .!") == "stop" and (self._busy or self._is_speaking()):
            self._be_quiet()
            self._conversation.stop()
        else:
            self._spoken_waiting += question.spoken
            self._work.put_nowait(question)

    async def _answer_next(self) -> None:
        self._replying = False
        item = await self._work.get()
        spoken = isinstance(item, _Question) and item.spoken
        self._spoken_waiting -= spoken
        self._busy, self._replying = True, spoken
        try:
            async with contextlib.AsyncExitStack() as stack:
                with contextlib.suppress(discord.HTTPException):
                    await stack.enter_async_context(item.place.typing())
                answer = await self._answer(item)
        finally:
            self._busy = False
        for note in answer.tools:
            await self._send(item.place, f"-# {note}")
        # Small print, so that the owner sees when a cloud model was used.
        await self._send(
            item.place, f"{answer.text}\n-# {answer.model}" if answer.model else answer.text
        )
        if answer.approval is not None:
            await self._ask_approval(item.place, answer.approval)
        if spoken:
            waiting = " I need your approval. The buttons are in our messages."
            await self._speak(f"{answer.text}{waiting if answer.approval else ''}", reply=True)

    async def _answer(self, item: _Question | _Decision) -> Answer:
        def work() -> Answer:
            if isinstance(item, _Question):
                return self._conversation.ask(item.text, item.key, interrupts=item.interrupts)
            return self._conversation.decide(item.approval_id, approved=item.approved)

        try:
            with logged_action("discord.answer"):
                async with asyncio.timeout(ANSWER_SECONDS):
                    return await asyncio.to_thread(work)
        except TimeoutError:
            self._conversation.stop()
            return _problem("That took too long, so I stopped.")
        except PageError as error:
            return _problem(error.message)
        except Exception as error:
            return _problem(f"Something went wrong ({type(error).__name__}). See the log.")

    async def _send(self, place: _Place, text: str) -> None:
        for part in split_message(text, LONGEST_MESSAGE):
            await place.send(part, suppress_embeds=True)

    async def _ask_approval(self, place: _Place, approval: Approval) -> None:
        """Show exactly what would happen. Nothing in it may be hidden by formatting."""
        view = discord.ui.View(timeout=None)
        for label, style, prefix in (
            ("Approve", discord.ButtonStyle.danger, _APPROVE),
            ("Cancel", discord.ButtonStyle.secondary, _REFUSE),
        ):
            view.add_item(
                discord.ui.Button(label=label, style=style, custom_id=f"{prefix}{approval.id}")
            )
        effect = literally(approval.effect)
        parts = split_message(f"**This needs your approval:**\n{effect}", LONGEST_MESSAGE)
        for part in parts[:-1]:
            await place.send(part, suppress_embeds=True)
        await place.send(parts[-1], view=view, suppress_embeds=True)

    async def _owner(self) -> discord.DMChannel:
        user = self.get_user(self._owner_id) or await self.fetch_user(self._owner_id)
        return user.dm_channel or await user.create_dm()

    # Messages that P.A.G.E sends by itself

    async def _look(self) -> None:
        await self.wait_until_ready()
        await asyncio.to_thread(self._modules.refresh)
        if not is_on(self._modules):
            await self.close()
            return
        for notice in await asyncio.to_thread(self._modules.outbox.undelivered, CHANNEL):
            place = await self._owner()
            for index, part in enumerate(split_message(notice.text, LONGEST_MESSAGE)):
                # Discord drops a repeat with the same nonce, in case marking it failed.
                await place.send(part, nonce=f"notice-{notice.id}-{index}", suppress_embeds=True)
            await asyncio.to_thread(self._modules.outbox.mark_delivered, CHANNEL, notice.id)
            if notice.urgent and self._is_fresh(notice):
                await self._call_owner(notice)
        await self._ring()
        await asyncio.sleep(LOOK_SECONDS)

    # Private calls. Discord lets no bot into a direct call, so a voice channel takes its place.

    async def _call_owner(self, notice: Notice) -> None:
        """Say something urgent in a call. It was written already, in case nobody picks up."""
        if not self._room_id:
            return
        call = self._call()
        if call is not None and self._owner_id in call.channel.voice_states:
            await self._speak(notice.text)
            return
        self._to_say.append(notice)
        room = self._room()
        if room is None:
            await self._send(
                await self._owner(), "I can't find the call room. Check PAGE_DISCORD_CALL_ROOM_ID."
            )
        elif self._owner_id in room.voice_states or self._speech is None:
            await self._pick_up()  # Without speech, this says what is missing.
        else:
            self._rings_left = RINGS
            self._next_ring = 0

    async def _ring(self) -> None:
        """Send the next message of a call, when it is time."""
        room = self._room()
        if self._rings_left and room is not None and self.loop.time() >= self._next_ring:
            self._rings_left -= 1
            self._next_ring = self.loop.time() + RING_SECONDS
            await self._send(await self._owner(), f"📞 I'm calling you. Join me: {room.jump_url}")

    async def _pick_up(self) -> None:
        """Join the owner, and say what the call is about."""
        self._rings_left = 0
        waiting, self._to_say = self._to_say, []
        try:
            await self.join_owner()
            news = [notice.text for notice in waiting if self._is_fresh(notice)]
            await self._speak("\n".join(news) or "I'm listening.")
        except Exception as error:
            # In a call that stays silent, the owner cannot know what is wrong. So write it.
            log_failure("discord.call", type(error).__name__)
            known = isinstance(error, PageError)
            problem = error.message if known else f"The call failed ({type(error).__name__})."
            await self._send(await self._owner(), problem)

    def _room(self) -> discord.VoiceChannel | None:
        room = self.get_channel(self._room_id)
        if isinstance(room, discord.VoiceChannel) and room.guild.id == self._server_id:
            return room
        return None

    def _is_fresh(self, notice: Notice) -> bool:
        return self._modules.clock.now() - notice.created_at < FRESH

    # The voice call

    def call_name(self) -> str | None:
        call = self._call()
        return call.channel.name if call else None

    async def join_owner(self) -> str:
        """Join the voice channel that the owner is in."""
        async with self._joining:
            return await self._join_owner()

    async def _join_owner(self) -> str:
        if self._speech is None:
            raise PageError(
                "speech_missing", "I can't hear or speak yet. Run `page discord --download-speech`."
            )
        try:
            discord.opus.Encoder.get_opus_version()
        except discord.opus.OpusNotLoaded:
            raise PageError(
                "opus_missing",
                "I can't use sound: the Opus library is missing. On Ubuntu, run"
                " `sudo apt install libopus0`, then restart me.",
            ) from None
        server = self.get_guild(self._server_id)
        if server is None:
            raise PageError("server_missing", "I'm not on your Discord server. Check its ID.")
        place = next(
            (
                channel
                for channel in server.voice_channels
                if self._owner_id in channel.voice_states
            ),
            None,
        )
        if place is None:
            raise PageError("owner_not_in_call", "Join a voice channel first, then ask me again.")
        call = self._call()
        if call is not None and call.channel.id == place.id:
            return place.name
        await self.leave_call()
        ear = OwnerEar(self._owner_id, self._sounds.put_nowait)
        try:
            call = await place.connect(
                cls=lambda client, channel: ListeningClient(client, channel, ear),
                timeout=CALL_SECONDS - KEYS_SECONDS - 5,
            )
        except (discord.DiscordException, RuntimeError, OSError, TimeoutError) as error:
            log_failure("discord.join", type(error).__name__)
            raise PageError(
                "call_failed",
                "I could not join. I need permission to view, connect and speak there.",
            ) from None
        call.listen()
        try:
            async with asyncio.timeout(KEYS_SECONDS):
                while not call.has_keys():
                    await asyncio.sleep(0.05)
        except TimeoutError:
            await self.leave_call()
            raise PageError(
                "call_not_encrypted",
                "I left the call again: its encryption did not start, so we could not have heard"
                " each other. Please try once more.",
            ) from None
        return place.name

    async def leave_call(self) -> None:
        for client in list(self.voice_clients):
            await client.disconnect(force=True)

    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        room = self._room()
        if (
            member.id == self._owner_id
            and room is not None
            and after.channel == room
            and before.channel != room
        ):
            await self._pick_up()
            return
        call = self._call()
        if call is None:
            return
        if member.id == self._owner_id and self._owner_id not in call.channel.voice_states:
            await self.leave_call()
        elif not self._is_alone(call):
            # Somebody else came in, and an answer can be private.
            self._be_quiet()

    def _call(self) -> ListeningClient | None:
        return next(
            (call for call in self.voice_clients if isinstance(call, ListeningClient)), None
        )

    def _is_alone(self, call: ListeningClient) -> bool:
        me = self.user.id if self.user else 0
        return not set(call.channel.voice_states) - {self._owner_id, me}

    async def _tick(self) -> None:
        call = self._call()
        if call is not None:
            call.ear.tick()
            if call.is_paused() and not self._is_listening(call):
                call.resume()  # It was no interruption after all, so nothing is left out.
        await asyncio.sleep(0.1)

    def _is_listening(self, call: ListeningClient) -> bool:
        """Whether the owner is speaking, or said something that is not text yet."""
        return call.ear.voiced is not None or not self._sounds.empty() or self._understanding

    async def _notice_interruption(self) -> None:
        """Fall silent once the owner has said a few words. What they mean is decided later."""
        await asyncio.sleep(0.2)
        call = self._call()
        if call is None or self._speech is None or not call.is_playing():
            return
        if (call.ear.voiced or 0) < FEW_WORDS_SECONDS:
            return
        latest = call.ear.latest(LATEST_SECONDS)
        heard = await asyncio.to_thread(self._speech.transcribe, latest)
        # If the owner has finished meanwhile, `_listen_next` has the whole sentence.
        if call.ear.voiced is not None and call.is_playing() and talks_over(heard, self._saying):
            call.pause()

    async def _listen_next(self) -> None:
        """Turn one sentence into text, and queue it if it was meant for P.A.G.E."""
        audio = await self._sounds.get()
        self._understanding = True
        try:
            reply = await self._understand(audio)
        finally:
            self._understanding = False
        if reply:
            await self._speak(reply)

    async def _understand(self, audio: Audio) -> str:
        """Do what a sentence asks for. Returns what to say at once, if anything."""
        call = self._call()
        if call is None or self._speech is None:
            return ""
        during_speech = self._is_speaking()
        overlapped = self.loop.time() - audio.seconds - PAUSE_SECONDS < self._spoke_until
        interrupts = self._replying or (during_speech and self._saying_reply)
        try:
            with logged_action("discord.transcribe"):
                said = await asyncio.to_thread(self._speech.transcribe, audio)
        except Exception:
            # `logged_action` has noted it. The owner is waiting for an answer.
            return (
                "" if during_speech else "Sorry, I could not listen to that. Please say it again."
            )
        if during_speech:
            if not talks_over(said, self._saying):
                return ""  # A cough or a "yes, yes". P.A.G.E just goes on.
            self._be_quiet()
            if wants_quiet(addressed(said, alone=True) or ""):
                self._conversation.stop()
                return ""
        elif overlapped and is_echo(said, self._saying):
            return ""
        if not said:
            again = "Sorry, I did not catch that. Please say it again."
            return again if audio.seconds >= WORTH_ASKING_SECONDS else ""
        text = addressed(said, alone=self._is_alone(call))
        if text is None:
            return ""
        if not text:
            return "Yes?"
        place = await self._owner()
        await self._send(place, f"> You said: {literally(text)}")
        key = f"voice-{uuid.uuid4().hex}"
        self._take(_Question(text[:MAX_MESSAGE], key, place, spoken=True, interrupts=interrupts))
        return ""

    async def _speak(self, text: str, *, reply: bool = False) -> None:
        """Say something once the owner is silent, but only if nobody else is there to hear it.

        If the owner went on speaking, a `reply` is left to the answer to that.
        """
        call = self._call()
        words = for_speech(text, "in our messages")
        if call is None or self._speech is None or not words or not self._is_alone(call):
            return
        with logged_action("discord.speak"):
            sound = CallSound(await asyncio.to_thread(self._speech.speak, words))
        while call.is_connected() and self._is_listening(call):
            await asyncio.sleep(0.05)
        if reply and self._spoken_waiting:
            return
        if call.is_connected() and self._is_alone(call):
            self._be_quiet()
            self._saying, self._saying_reply = words, reply
            call.play(sound, after=self._note_end)

    def _note_end(self, error: Exception | None) -> None:
        # Called in the thread that played the sound.
        self._spoke_until = self.loop.time()
        if error is not None:
            log_failure("discord.play", type(error).__name__)

    def _is_speaking(self) -> bool:
        call = self._call()
        return call is not None and (call.is_playing() or call.is_paused())

    def _be_quiet(self) -> None:
        call = self._call()
        if call is not None:
            call.stop()


def is_on(modules: Modules) -> bool:
    return any(module.name == CHANNEL and module.state is State.ON for module in modules.all)


def serve(
    modules: Modules,
    router: Router,
    speech: Speech | None,
    token: str,
    link: CallLink,
) -> None:
    """Stay connected until stopped. While the module is off, wait without a connection."""
    if not modules.settings.discord_owner_id:
        raise PageError("owner_missing", "Set PAGE_DISCORD_OWNER_ID to your Discord user ID.")
    runner = ToolRunner(modules)
    transcript = StoredTranscript(modules.database, modules.clock, CHANNEL)
    instant = InstantRoute(modules, runner)
    chat = Chat(modules, runner, instant, router, start=run_now, transcript=transcript)
    conversation = Conversation(modules, chat)

    async def connect() -> None:
        task = asyncio.current_task()
        if task is not None:
            with contextlib.suppress(NotImplementedError):
                asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
        while True:
            modules.refresh()
            if is_on(modules):
                async with Bot(modules, conversation, speech) as bot:
                    link.bot = bot
                    try:
                        await bot.start(token)
                    finally:
                        link.bot = None
            await asyncio.sleep(LOOK_SECONDS)

    try:
        asyncio.run(connect())
    except (KeyboardInterrupt, asyncio.CancelledError):
        # Ctrl+C and systemd's stop are the normal ways to end.
        return
    except discord.LoginFailure:
        raise PageError("token_refused", "Discord refused the bot token. Set a new one.") from None
    except (discord.DiscordException, aiohttp.ClientError, OSError) as error:
        raise PageError(
            "discord_unreachable", f"Cannot connect to Discord ({type(error).__name__})."
        ) from None


def _problem(text: str) -> Answer:
    return Answer([Line(Who.PROBLEM, text)], None)
