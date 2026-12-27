"""The web server. It listens on this machine only, and passes every request to the core."""

import json
import socket
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import closing, suppress
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path

import uvicorn
from anyio import fail_after, sleep, to_thread
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from page.adapters.recognition.owner import SAMPLES, OwnerCheck
from page.adapters.web.access import (
    COOKIE,
    PHOTO,
    RECORDING,
    cookie_value,
    is_from_the_page,
    is_key,
    is_signed_in,
    is_the_laptop,
    sign_in_key,
)
from page.adapters.web.voice import (
    LARGEST_PHOTO,
    LARGEST_RECORDING,
    LoadSpeech,
    WebVoice,
    latest_answer,
    recording,
)
from page.core.chat import MAX_MESSAGE, Chat
from page.core.errors import PageError
from page.core.instant import InstantRoute
from page.core.jobs import JobRunner
from page.core.logging import log_failure, logged_action
from page.core.modules import Modules, State
from page.core.ports import LaptopDoor, LaptopReport, Order, OrderResult
from page.core.registry import Place, Row, Tile
from page.core.router import Mode, Router
from page.core.runner import ToolRunner
from page.core.transcript import StoredTranscript

HOST = "127.0.0.1"
CHANNEL = "web"
LARGEST_BODY = 64 * 1024
TIME_LIMIT_SECONDS = 10
VOICE_LIMIT_SECONDS = 60
"""Loading the speech models and recognising a long sentence take a while on a small machine."""
LAPTOP_WAITS_SECONDS = 25
"""How long the laptop's question for an order stays open, so that an order arrives at once."""
_LOOK_FOR_ORDERS_EVERY = 0.5
MOST_WAITING = 8
"""How many rows the card "Needs you" has at most."""
_SIGNED_IN_SECONDS = 90 * 24 * 3600
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:;"
        " font-src 'self';"
        " connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
_STATIC = {
    "/": ("index.html", "text/html"),
    "/dashboard": ("dashboard.html", "text/html"),
    **{
        f"/{name}": (name, kind)
        for kind, names in {
            "text/javascript": (
                "connection.js",
                "page.js",
                "dashboard.js",
                "globe.js",
                "land.js",
                "voice.js",
                "microphone.js",
                "camera.js",
                "lesson.js",
            ),
            "text/css": ("page.css", "dashboard.css"),
            "font/woff2": (
                "saira-300.woff2",
                "saira-400.woff2",
                "saira-600.woff2",
                "saira-ext-400.woff2",
            ),
        }.items()
        for name in names
    },
}
_STATUS = {
    "approval_required": 409,
    "not_found": 404,
    "not_signed_in": 401,
    "not_from_page": 403,
    "not_recognised": 403,
    "too_large": 413,
    "timed_out": 504,
}

type _Endpoint = Callable[[Request], Awaitable[Response]]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Login(_Body):
    key: str


class _RunTool(_Body):
    input: dict[str, object] = Field(default_factory=dict[str, object])
    approved: bool = False


class _Switch(_Body):
    on: bool


class _Say(_Body):
    text: str = Field(max_length=MAX_MESSAGE)
    key: str = Field(min_length=1, max_length=100)
    interrupts: bool = False


class _Choice(_Body):
    mode: Mode


class _Dismiss(_Body):
    id: int


class _Decision(_Body):
    id: str
    approved: bool


def create_app(
    modules: Modules,
    key: str,
    router: Router,
    load_speech: LoadSpeech | None = None,
    owner: OwnerCheck | None = None,
) -> Starlette:
    """Build the web application. `key` is what the owner signs in with."""
    runner = ToolRunner(modules)
    instant = InstantRoute(modules, runner)
    transcript = StoredTranscript(modules.database, modules.clock, CHANNEL)
    chat = Chat(modules, runner, instant, router, transcript=transcript)

    voice = WebVoice(load_speech, owner)

    async def static(request: Request) -> Response:
        name, kind = _STATIC[request.url.path]
        return Response((files(__package__) / "static" / name).read_bytes(), media_type=kind)

    async def login(request: Request) -> Response:
        body = await _read(request, _Login)
        if not is_key(body.key, key):
            raise PageError("not_signed_in", "That is not the sign-in key.")
        response = JSONResponse({})
        response.set_cookie(
            COOKIE,
            cookie_value(key),
            max_age=_SIGNED_IN_SECONDS,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
        )
        return response

    async def logout(_: Request) -> Response:
        response = JSONResponse({})
        response.delete_cookie(COOKIE)
        return response

    def describe_models() -> object:
        return {
            "local": router.has_local,
            "cloud": router.has_cloud,
            "mode": router.mode.value,
            "usage": [
                {
                    "model": item.model,
                    "used": item.used,
                    "limit": item.limit,
                    "blocked_until": item.blocked_until and item.blocked_until.isoformat(),
                }
                for item in router.usage()
            ],
        }

    def describe_state() -> object:
        modules.refresh()
        return {
            "timezone": modules.settings.timezone,
            "examples": instant.examples(),
            "models": describe_models(),
            "modules": [
                {
                    "name": module.name,
                    "state": module.state.value,
                    "error": module.error.message if module.error else None,
                    "panel": module.state is State.ON
                    and module.registry is not None
                    and module.registry.panel is not None,
                }
                for module in modules.all
            ],
        }

    async def state(_: Request) -> Response:
        return await _answer(describe_state)

    def needs_you() -> list[Tile]:
        """One card with everything that waits for the owner. No card if nothing does."""
        approval = chat.view().approval
        rows = [Row("An approval", approval.effect[:200], urgent=True)] if approval else []
        rows += modules.waiting()
        if len(rows) > MOST_WAITING:
            more = len(rows) - MOST_WAITING
            rows = [*rows[:MOST_WAITING], Row(f"And {more} more")]
        return [Tile("Needs you", rows, Place.YOU)] if rows else []

    async def dashboard(_: Request) -> Response:
        def work() -> object:
            modules.refresh()
            return {
                "timezone": modules.settings.timezone,
                "models": describe_models(),
                "voice": load_speech is not None,
                "tiles": [asdict(tile) for tile in (*needs_you(), *modules.tiles())],
                "shortcuts": [shortcut.name for shortcut in instant.shortcuts()],
                "examples": instant.examples(),
            }

        return await _answer(work)

    async def wake_voice(_: Request) -> Response:
        def work() -> object:
            voice.wake()
            return {}

        return await _answer(work, VOICE_LIMIT_SECONDS)

    async def hear(request: Request) -> Response:
        """Take the sound. The last `photo` bytes are what the camera saw, if there is one."""
        _expect(request, RECORDING)
        rate = _number(request, "rate")
        size = _number(request, "photo")
        body = await _body(request, LARGEST_RECORDING + min(size, LARGEST_PHOTO))
        if size > min(len(body), LARGEST_PHOTO):
            raise PageError("request_invalid", "The page sent something unexpected.")
        samples, photo = body[: len(body) - size], body[len(body) - size :]
        following = request.query_params.get("following") == "true"
        over = request.query_params.get("over") == "true"
        overlapped = request.query_params.get("overlapped") == "true"

        def work() -> object:
            if over:
                return {"said": voice.hear_over(samples, rate, photo=photo)}
            said = voice.hear(
                samples, rate, following=following, overlapped=overlapped, photo=photo
            )
            return {"said": said}

        return await _answer(work, VOICE_LIMIT_SECONDS)

    async def interrupts(request: Request) -> Response:
        """Whether the sound of the last seconds is reason enough for P.A.G.E to stop speaking."""
        _expect(request, RECORDING)
        rate = _number(request, "rate")
        samples = await _body(request, LARGEST_RECORDING)

        def work() -> object:
            return {"interrupts": voice.interrupts(samples, rate)}

        return await _answer(work, VOICE_LIMIT_SECONDS)

    async def speak(request: Request) -> Response:
        """Read out the latest answer, or a message by its number. Never a text from outside.

        The answer is one WAV file per sentence, one after the other, each sent once it is made.
        """
        notice = request.query_params.get("notice")

        def work() -> tuple[bytes, Iterator[bytes]]:
            if notice is None:
                text = latest_answer(chat.view())
            else:
                waiting = modules.outbox.undelivered(CHANNEL)
                text = next((item.text for item in waiting if str(item.id) == notice), "")
            sentences = voice.say(text)
            first = next(sentences, b"")
            if not first:
                raise PageError("not_found", "There is nothing to say.")
            return first, sentences

        # The first sentence is made before the answer starts, so that a problem still has a status.
        first, rest = await _wait(work, VOICE_LIMIT_SECONDS)
        return StreamingResponse(_speech(first, rest), media_type="audio/wav")

    def the_owner() -> OwnerCheck:
        if owner is None:
            raise PageError("recognition_missing", "I can't learn voices or faces here.")
        return owner

    async def knows(_: Request) -> Response:
        def work() -> object:
            known = the_owner().known()
            return {"voice": bool(known.voice), "face": bool(known.faces), "samples": SAMPLES}

        return await _answer(work)

    async def learn_voice(request: Request) -> Response:
        _expect(request, RECORDING)
        samples = await _body(request, LARGEST_RECORDING)
        rate = _number(request, "rate")
        first = request.query_params.get("first") == "true"

        def work() -> object:
            return {"left": the_owner().learn_voice(recording(samples, rate), first=first)}

        return await _answer(work, VOICE_LIMIT_SECONDS)

    async def learn_face(request: Request) -> Response:
        _expect(request, PHOTO)
        photo = await _body(request, LARGEST_PHOTO)
        first = request.query_params.get("first") == "true"

        def work() -> object:
            return {"left": the_owner().learn_face(photo, first=first)}

        return await _answer(work, VOICE_LIMIT_SECONDS)

    async def forget_owner(_: Request) -> Response:
        def work() -> object:
            with logged_action("owner.forget"):
                the_owner().forget()
            return {}

        return await _answer(work)

    async def run_tool(request: Request) -> Response:
        body = await _read(request, _RunTool)
        name = request.path_params["name"]

        def work() -> object:
            modules.refresh()
            return runner.run(name, body.input, approved=body.approved).model_dump(mode="json")

        return await _answer(work)

    async def switch(request: Request) -> Response:
        body = await _read(request, _Switch)
        name = request.path_params["name"]

        def work() -> object:
            with logged_action("module.switch"):
                modules.switch(name, on=body.on)
            return describe_state()

        return await _answer(work)

    async def say(request: Request) -> Response:
        body = await _read(request, _Say)

        def work() -> object:
            modules.refresh()
            chat.send(body.text, body.key, interrupts=body.interrupts)
            return asdict(chat.view())

        return await _answer(work)

    async def read_chat(_: Request) -> Response:
        return JSONResponse(asdict(chat.view()))

    async def decide(request: Request) -> Response:
        body = await _read(request, _Decision)
        chat.decide(body.id, approved=body.approved)
        return JSONResponse(asdict(chat.view()))

    async def models(_: Request) -> Response:
        return await _answer(describe_models)

    async def choose_mode(request: Request) -> Response:
        body = await _read(request, _Choice)

        def work() -> object:
            router.set_mode(body.mode)
            return describe_models()

        return await _answer(work)

    async def make_private(request: Request) -> Response:
        body = await _read(request, _Switch)
        chat.set_private(body.on)
        return JSONResponse(asdict(chat.view()))

    async def ask_cloud(_: Request) -> Response:
        chat.ask_cloud()
        return JSONResponse(asdict(chat.view()))

    async def notices(_: Request) -> Response:
        def work() -> object:
            return [
                {"id": item.id, "text": item.text, "created_at": item.created_at.isoformat()}
                for item in modules.outbox.undelivered(CHANNEL)
            ]

        return await _answer(work)

    async def dismiss(request: Request) -> Response:
        body = await _read(request, _Dismiss)
        await _answer(lambda: modules.outbox.mark_delivered(CHANNEL, body.id))
        return JSONResponse({})

    async def stop(_: Request) -> Response:
        chat.stop()
        return JSONResponse(asdict(chat.view()))

    async def clear(_: Request) -> Response:
        chat.clear()
        return JSONResponse(asdict(chat.view()))

    async def panel(request: Request) -> Response:
        name = request.path_params["name"]
        for registry in modules.active:
            if registry.module == name and registry.panel is not None:
                return Response(registry.panel.read_bytes(), media_type="text/javascript")
        raise PageError("not_found", f"{name} has no panel.")

    def laptop_door() -> LaptopDoor:
        modules.refresh()
        door = modules.laptop
        if door is None:
            raise PageError("not_found", "The laptop module is off.")
        return door

    async def give_order(request: Request) -> Response:
        """Hear how the laptop is, and answer as soon as there is something to do."""
        report = await _read(request, LaptopReport)

        def arrive() -> LaptopDoor:
            door = laptop_door()
            door.report(report)
            return door

        door = await _wait(arrive, TIME_LIMIT_SECONDS)
        order: Order | None = None
        for _ in range(int(LAPTOP_WAITS_SECONDS / _LOOK_FOR_ORDERS_EVERY)):
            # An order that was taken for a laptop that has gone would be lost.
            if await request.is_disconnected():
                break
            order = await _wait(door.take, TIME_LIMIT_SECONDS)
            if order is not None:
                break
            await sleep(_LOOK_FOR_ORDERS_EVERY)
        return JSONResponse({"order": order and order.model_dump(mode="json")})

    async def take_result(request: Request) -> Response:
        result = await _read(request, OrderResult)

        def work() -> object:
            laptop_door().finish(result)
            return {}

        return await _answer(work)

    def route(
        path: str,
        endpoint: _Endpoint,
        method: str,
        *,
        public: bool = False,
        laptop: bool = False,
    ) -> Route:
        async def guarded(request: Request) -> Response:
            try:
                if laptop:
                    _check_laptop(request, modules.settings.data_dir)
                else:
                    _check_access(request, None if public else key)
                response = await endpoint(request)
            except PageError as error:
                status = _STATUS.get(error.code, 400)
                response = JSONResponse(
                    {"code": error.code, "message": error.message}, status_code=status
                )
            except Exception as error:
                log_failure("web.request", type(error).__name__)
                response = JSONResponse(
                    {"code": "crashed", "message": "Something went wrong. See the log."},
                    status_code=500,
                )
            response.headers.update(_HEADERS)
            return response

        return Route(path, guarded, methods=[method])

    return Starlette(
        routes=[
            *(route(path, static, "GET", public=True) for path in _STATIC),
            route("/api/login", login, "POST", public=True),
            route("/api/logout", logout, "POST"),
            route("/api/state", state, "GET"),
            route("/api/dashboard", dashboard, "GET"),
            route("/api/voice", wake_voice, "POST"),
            route("/api/voice/heard", hear, "POST"),
            route("/api/voice/interrupts", interrupts, "POST"),
            route("/api/voice/speech", speak, "GET"),
            route("/api/owner", knows, "GET"),
            route("/api/owner/voice", learn_voice, "POST"),
            route("/api/owner/face", learn_face, "POST"),
            route("/api/owner/forget", forget_owner, "POST"),
            route("/api/chat", read_chat, "GET"),
            route("/api/chat", say, "POST"),
            route("/api/chat/approval", decide, "POST"),
            route("/api/chat/stop", stop, "POST"),
            route("/api/chat/clear", clear, "POST"),
            route("/api/chat/private", make_private, "POST"),
            route("/api/chat/cloud", ask_cloud, "POST"),
            route("/api/models", models, "GET"),
            route("/api/models", choose_mode, "POST"),
            route("/api/notices", notices, "GET"),
            route("/api/notices", dismiss, "POST"),
            route("/api/tools/{name}", run_tool, "POST"),
            route("/api/modules/{name}", switch, "POST"),
            route("/modules/{name}/panel.js", panel, "GET"),
            route("/api/laptop/orders", give_order, "POST", laptop=True),
            route("/api/laptop/results", take_result, "POST", laptop=True),
        ],
        middleware=[
            Middleware(
                TrustedHostMiddleware,
                allowed_hosts=modules.settings.allowed_hosts,
                www_redirect=False,
            )
        ],
    )


def serve(
    modules: Modules,
    router: Router,
    load_speech: LoadSpeech | None = None,
    owner: OwnerCheck | None = None,
) -> None:
    """Run the web server until it is stopped."""
    app = create_app(modules, sign_in_key(modules.settings.data_dir), router, load_speech, owner)
    try:
        listener = socket.create_server((HOST, modules.settings.web_port))
    except OSError:
        raise PageError(
            "port_in_use",
            f"Port {modules.settings.web_port} is taken. Is the page already running?",
        ) from None
    # The laptop's question stays open, so do not wait for its end when stopping.
    # Uvicorn's own logs would include addresses, so it logs through ours, which drops them.
    config = uvicorn.Config(
        app, log_config=None, access_log=False, server_header=False, timeout_graceful_shutdown=2
    )
    # Ctrl+C is the normal way to stop, not an error.
    jobs = JobRunner(modules)
    jobs.start()
    with closing(listener), suppress(KeyboardInterrupt):
        uvicorn.Server(config).run(sockets=[listener])
    jobs.stop()


def _check_access(request: Request, key: str | None) -> None:
    """Refuse strangers and other websites. `key` is None where signing in is not needed."""
    if key is not None and not is_signed_in(request, key):
        raise PageError("not_signed_in", "Sign in first.")
    if request.method == "POST" and not is_from_the_page(request):
        raise PageError("not_from_page", "This request did not come from the page.")


def _check_laptop(request: Request, data_dir: Path) -> None:
    """The laptop has a key of its own. It opens nothing else, and the page's key not this."""
    if not is_the_laptop(request, data_dir):
        raise PageError("not_signed_in", "This is not the key from `page laptop-key`.")


async def _read[Model: BaseModel](request: Request, model: type[Model]) -> Model:
    try:
        return model.model_validate(json.loads(await _body(request, LARGEST_BODY)))
    except (ValidationError, ValueError, RecursionError):
        raise PageError("request_invalid", "The page sent something unexpected.") from None


def _expect(request: Request, kind: str) -> None:
    if request.headers["content-type"].partition(";")[0] != kind:
        raise PageError("request_invalid", "The page sent something unexpected.")


def _number(request: Request, name: str) -> int:
    text = request.query_params.get(name, "")
    return int(text) if text.isdecimal() and len(text) < 7 else 0


async def _body(request: Request, largest: int) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > largest:
            raise PageError("too_large", "That is too much at once.")
    return bytes(body)


async def _answer(work: Callable[[], object], limit: float | None = None) -> Response:
    return JSONResponse(await _wait(work, TIME_LIMIT_SECONDS if limit is None else limit))


async def _speech(first: bytes, rest: Iterator[bytes]) -> AsyncIterator[bytes]:
    """Send sentence after sentence. If one fails, the speech ends: the text is on the screen."""
    sentence = first
    while sentence:
        yield sentence
        try:
            sentence = await _wait(lambda: next(rest, b""), VOICE_LIMIT_SECONDS)
        except Exception as error:
            log_failure("web.speech", type(error).__name__)
            return


async def _wait[Result](work: Callable[[], Result], limit: float) -> Result:
    """Do blocking work in a thread, and stop waiting if it hangs.

    Python cannot stop a thread, so work that hangs may still finish later.
    """
    try:
        with fail_after(limit):
            return await to_thread.run_sync(work, abandon_on_cancel=True)
    except TimeoutError:
        raise PageError(
            "timed_out", "That took too long. It may still finish, so check before you retry."
        ) from None
