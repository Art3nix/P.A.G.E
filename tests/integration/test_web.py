"""The web page's server, with the real focus module and a broken one next to it."""

import re
import time
from pathlib import Path

import pytest
from fake_ollama import MODEL, FakeOllama, demo, running
from fakes import FakeClock, source
from pydantic import BaseModel
from starlette.testclient import TestClient

from page.adapters.models.ollama import OllamaProvider
from page.adapters.recognition.owner import SAMPLES, OwnerCheck, Print
from page.adapters.web import server
from page.adapters.web.server import LARGEST_BODY, create_app
from page.adapters.web.voice import LARGEST_PHOTO, LARGEST_RECORDING, latest_answer
from page.app import MODULES
from page.core.chat import Approval, ChatView
from page.core.config import Settings
from page.core.modules import Modules
from page.core.ports import Audio
from page.core.registry import Access, Registry, Tool
from page.core.router import Router

KEY = "an-invented-key-for-tests"
HOME = "http://127.0.0.1:8765"


class Nothing(BaseModel):
    pass


def _broken(_: Registry) -> None:
    raise RuntimeError


def _slow(registry: Registry) -> None:
    def wait(request: Nothing) -> BaseModel:
        time.sleep(0.3)
        return request

    registry.add_tool(Tool("wait", "Wait.", Access.READ, Nothing, wait))


@pytest.fixture
def visitor(tmp_path: Path, clock: FakeClock) -> TestClient:
    settings = Settings(data_dir=tmp_path / "data", web_hosts="page.example")
    sources = [*MODULES, source("broken", _broken), source("slow", _slow)]
    modules = Modules(settings, clock, sources)
    modules.migrate()
    return TestClient(
        create_app(modules, KEY, Router(modules.database, modules.clock)), base_url=HOME
    )


@pytest.fixture
def owner(visitor: TestClient) -> TestClient:
    assert visitor.post("/api/login", json={"key": KEY}).status_code == 200
    return visitor


def test_strangers_get_only_the_sign_in_page(visitor: TestClient) -> None:
    assert visitor.get("/").status_code == 200
    assert visitor.post("/api/login", json={"key": "guess"}).status_code == 401
    assert visitor.get("/api/state").status_code == 401
    assert visitor.get("/modules/focus/panel.js").status_code == 401
    assert visitor.post("/api/tools/focus_start", json={}).status_code == 401
    assert visitor.get("/api/chat").status_code == 401
    for path in ("", "/approval", "/stop", "/clear"):
        assert visitor.post(f"/api/chat{path}", json={}).status_code == 401
    assert visitor.post("/api/modules/focus", json={"on": False}).status_code == 401


def test_the_cookie_is_locked_down(visitor: TestClient) -> None:
    cookie = visitor.post("/api/login", json={"key": KEY}).headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Secure" not in cookie
    assert KEY not in cookie
    secure = visitor.post("https://page.example/api/login", json={"key": KEY})
    assert "Secure" in secure.headers["set-cookie"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://elsewhere.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Content-Type": "text/plain"},
    ],
)
def test_other_websites_cannot_send_changes(owner: TestClient, headers: dict[str, str]) -> None:
    answer = owner.post(
        "/api/tools/focus_start",
        content="{}",
        headers={"Content-Type": "application/json", **headers},
    )
    assert answer.status_code == 403
    assert owner.post("/api/tools/focus_today", json={}).json()["sessions"] == []


def test_unknown_host_names_are_refused(owner: TestClient) -> None:
    # Stops a website that points its own name at this machine.
    assert owner.get("/", headers={"Host": "evil.example"}).status_code == 400
    assert owner.get("/", headers={"Host": "page.example"}).status_code == 200


def test_the_page_shows_a_broken_module_and_the_rest_works(owner: TestClient) -> None:
    state = owner.get("/api/state").json()
    modules = {module["name"]: module for module in state["modules"]}
    assert modules["focus"]["state"] == "on"
    assert modules["focus"]["panel"]
    assert modules["broken"]["state"] == "failed"
    assert "RuntimeError" in modules["broken"]["error"]
    assert "mount" in owner.get("/modules/focus/panel.js").text
    assert owner.post("/api/tools/focus_start", json={"input": {"task": "tea"}}).json()["task"]


def test_switching_a_module_on_the_page(owner: TestClient) -> None:
    def switch(on: bool) -> str:
        state = owner.post("/api/modules/focus", json={"on": on}).json()
        return next(item["state"] for item in state["modules"] if item["name"] == "focus")

    assert switch(on=False) == "off"
    assert owner.get("/modules/focus/panel.js").status_code == 404
    assert owner.post("/api/tools/focus_start", json={}).status_code == 400
    assert switch(on=True) == "on"
    assert owner.post("/api/tools/focus_start", json={}).status_code == 200


def test_a_delete_waits_for_approval(owner: TestClient) -> None:
    session = owner.post("/api/tools/focus_start", json={"input": {"task": "tea"}}).json()
    request = {"input": {"session_id": session["id"]}}
    answer = owner.post("/api/tools/focus_delete", json=request)
    assert answer.status_code == 409
    assert "tea" in answer.json()["message"]
    assert owner.post("/api/tools/focus_delete", json={**request, "approved": True}).is_success
    assert owner.post("/api/tools/focus_today", json={}).json()["sessions"] == []


def test_typed_sentences(owner: TestClient) -> None:
    request = {"text": "focus on tea for 5 minutes", "key": "a"}
    for _ in range(2):
        lines = owner.post("/api/chat", json=request).json()["lines"]
        assert lines == [
            {"who": "owner", "text": "focus on tea for 5 minutes", "route": None, "reason": None},
            {
                "who": "page",
                "text": "Focusing on tea for 5 minutes.",
                "route": "instant",
                "reason": None,
            },
        ]
    owner.post("/api/chat", json={"text": "sing a song", "key": "b"})
    while (chat := owner.get("/api/chat").json())["busy"]:
        time.sleep(0.01)
    assert chat["lines"][-1]["who"] == "problem"
    assert "no model" in chat["lines"][-1]["text"]
    assert owner.post("/api/chat/clear", json={}).json()["lines"] == []


def test_an_approval_in_the_chat(tmp_path: Path, clock: FakeClock) -> None:
    modules = Modules(Settings(data_dir=tmp_path), clock, MODULES)
    modules.migrate()
    with running(FakeOllama(demo)) as fake:
        local = OllamaProvider(fake.url, MODEL)
        router = Router(modules.database, modules.clock, local)
        app = create_app(modules, KEY, router)
        owner = TestClient(app, base_url=HOME)
        owner.post("/api/login", json={"key": KEY})
        assert owner.get("/api/state").json()["models"]["local"]
        owner.post("/api/tools/focus_start", json={"input": {"task": "tea"}})
        owner.post("/api/chat", json={"text": "delete the newest", "key": "a"})
        while (chat := owner.get("/api/chat").json())["busy"]:
            time.sleep(0.01)
        assert "tea" in chat["approval"]["effect"]
        [card, *_] = owner.get("/api/dashboard").json()["tiles"]
        assert (card["title"], card["rows"][0]["text"]) == ("Needs you", "An approval")
        assert "tea" in card["rows"][0]["detail"]
        decision = {"id": chat["approval"]["id"], "approved": True}
        assert owner.post("/api/chat/approval", json=decision).is_success
        while (chat := owner.get("/api/chat").json())["busy"]:
            time.sleep(0.01)
        assert owner.post("/api/chat/approval", json=decision).status_code == 400
        assert owner.post("/api/tools/focus_today", json={}).json()["sessions"] == []


def test_a_slow_tool_does_not_hold_up_the_page(
    owner: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server, "TIME_LIMIT_SECONDS", 0.05)
    answer = owner.post("/api/tools/wait", json={})
    assert answer.status_code == 504
    assert answer.json()["code"] == "timed_out"


@pytest.mark.parametrize("content", ["", "[]", "{", '{"key": 1}', "[" * 50000])
def test_bad_requests_are_refused(owner: TestClient, content: str) -> None:
    headers = {"Content-Type": "application/json"}
    assert owner.post("/api/login", content=content, headers=headers).status_code == 400


def test_huge_requests_are_refused(owner: TestClient) -> None:
    assert owner.post("/api/login", json={"key": "x" * LARGEST_BODY}).status_code == 413


def test_every_answer_limits_what_the_page_may_load(owner: TestClient) -> None:
    for path in ("/", "/page.js", "/api/state", "/modules/none/panel.js"):
        headers = owner.get(path).headers
        assert "script-src 'self'" in headers["content-security-policy"]
        assert headers["cache-control"] == "no-store"


def test_sign_out(owner: TestClient) -> None:
    owner.post("/api/logout", json={})
    assert owner.get("/api/state").status_code == 401


# The dashboard


def test_the_dashboard_has_everything_it_needs(visitor: TestClient) -> None:
    page = visitor.get("/dashboard").text
    assert 'src="/dashboard.js"' in page
    code = visitor.get("/dashboard.js").text
    for path in re.findall(r'(?:from|src=|href=|url\()\s*"(/[\w.-]+)"', page + code):
        if path != "/":
            assert visitor.get(path).status_code == 200, path
    styles = visitor.get("/dashboard.css").text
    for path in re.findall(r'url\("([^"]+)"\)', styles):
        font = visitor.get(path)
        assert (font.status_code, font.headers["content-type"]) == (200, "font/woff2")
    assert "font-src 'self'" in visitor.get("/dashboard").headers["content-security-policy"]
    assert visitor.get("/api/dashboard").status_code == 401


def test_the_dashboard_shows_modules_and_names_that_do_something(owner: TestClient) -> None:
    owner.post("/api/tools/reminders_add", json={"input": {"text": "buy tea"}})
    state = owner.get("/api/dashboard").json()
    tiles = {tile["title"]: tile for tile in state["tiles"]}
    assert tiles["To do"]["rows"][0]["text"] == "buy tea"
    assert tiles["To do"]["place"] == "you"
    assert "good morning" in state["shortcuts"]
    assert state["voice"] is False
    button = tiles["To do"]["rows"][0]["button"]
    owner.post(f"/api/tools/{button['tool']}", json={"input": button["input"]})
    assert "To do" not in {tile["title"] for tile in owner.get("/api/dashboard").json()["tiles"]}


def test_one_card_lists_what_needs_the_owner(owner: TestClient) -> None:
    def waiting() -> list[str]:
        first = owner.get("/api/dashboard").json()["tiles"][0]
        return [row["text"] for row in first["rows"]] if first["title"] == "Needs you" else []

    assert waiting() == ["Broken does not work"]
    owner.post("/api/modules/broken", json={"on": False})
    assert waiting() == []


# Voice


class FakeSpeech:
    """Hears what the samples spell, and speaks in silence."""

    def __init__(self) -> None:
        self.spoken: list[str] = []

    def transcribe(self, audio: Audio) -> str:
        return audio.samples.decode().strip()

    def speak(self, text: str) -> Audio:
        self.spoken.append(text)
        return Audio(b"\0\0" * 10, 22050)


@pytest.fixture
def speech() -> FakeSpeech:
    return FakeSpeech()


@pytest.fixture
def talker(tmp_path: Path, clock: FakeClock, speech: FakeSpeech) -> TestClient:
    modules = Modules(Settings(data_dir=tmp_path / "data"), clock, MODULES)
    modules.migrate()
    router = Router(modules.database, clock)
    client = TestClient(create_app(modules, KEY, router, lambda: speech), base_url=HOME)
    client.post("/api/login", json={"key": KEY})
    return client


def hear(client: TestClient, words: str, *, following: str = "false") -> object:
    content = words.encode()
    answer = client.post(
        f"/api/voice/heard?rate=16000&following={following}",
        content=content + b" " * (len(content) % 2),
        headers={"Content-Type": "audio/l16"},
    )
    assert answer.status_code == 200, answer.text
    return answer.json()["said"]


def test_only_what_is_meant_for_page_counts(talker: TestClient) -> None:
    assert talker.post("/api/voice", json={}).status_code == 200
    assert hear(talker, "Is anybody there?") is None
    assert hear(talker, "Page, system status.") == "system status."
    assert hear(talker, "Hey Paige!") == ""
    assert hear(talker, "And tomorrow?", following="true") == "And tomorrow?"
    assert hear(talker, "  ") is None, "a short noise is nobody's business"


@pytest.mark.parametrize(("seconds", "following"), [(3, "false"), (1, "true")])
def test_speech_without_words_is_not_met_with_silence(
    talker: TestClient, seconds: int, following: str
) -> None:
    answer = talker.post(
        f"/api/voice/heard?rate=8000&following={following}",
        content=b"  " * 8000 * seconds,
        headers={"Content-Type": "audio/l16"},
    )
    assert (answer.status_code, answer.json()["code"]) == (400, "not_understood")
    assert "say it again" in answer.json()["message"]


def test_it_reads_out_the_latest_answer_and_its_own_messages(
    talker: TestClient, speech: FakeSpeech
) -> None:
    assert talker.get("/api/voice/speech").status_code == 404
    talker.post("/api/chat", json={"text": "say Welcome back", "key": "1"})
    sound = talker.get("/api/voice/speech")
    assert sound.headers["content-type"] == "audio/wav"
    assert sound.content.startswith(b"RIFF")
    talker.post("/api/tools/reminders_add", json={"input": {"text": "tea", "in_minutes": 1}})
    assert talker.get("/api/voice/speech?notice=1").status_code == 404
    assert speech.spoken == ["Welcome back."]


def over(client: TestClient, words: str) -> object:
    """What P.A.G.E makes of words that were said while it spoke."""
    content = words.encode()
    content += b" " * (len(content) % 2)
    headers = {"Content-Type": "audio/l16"}
    looked = client.post("/api/voice/interrupts?rate=16000", content=content, headers=headers)
    heard = client.post("/api/voice/heard?rate=16000&over=true", content=content, headers=headers)
    said = heard.json()["said"]
    assert looked.json() == {"interrupts": said is not None}
    return said


def test_only_a_few_words_interrupt_it(talker: TestClient) -> None:
    talker.post("/api/chat", json={"text": "say The kettle is on already, sir", "key": "1"})
    talker.get("/api/voice/speech")
    assert over(talker, "  ") is None
    assert over(talker, "yes yes") is None
    assert over(talker, "the kettle is on already") is None, "its own voice"
    assert over(talker, "and what about tea") == "and what about tea"
    assert over(talker, "Page, louder") == "louder"
    assert over(talker, "stop") == over(talker, "Page?") == ""
    # The end of a sentence that began while it spoke may be its own voice too.
    after = "true&overlapped=true"
    assert hear(talker, "the kettle is on already", following=after) is None
    assert hear(talker, "already", following=after) == "already"
    assert hear(talker, "the kettle is on already", following="true") is not None
    message = {"text": "say Tea it is", "key": "2", "interrupts": True}
    assert talker.post("/api/chat", json=message).status_code == 200


def test_a_long_answer_is_spoken_sentence_by_sentence(
    talker: TestClient, speech: FakeSpeech, monkeypatch: pytest.MonkeyPatch
) -> None:
    talker.post(
        "/api/chat", json={"text": "say The kettle is on. The tea is ready now", "key": "1"}
    )
    sound = talker.get("/api/voice/speech").content
    assert speech.spoken == ["The kettle is on. The tea is ready now."]

    speech.spoken.clear()
    text = "say The kettle is on already. The tea is ready now. Do sit down, please"
    talker.post("/api/chat", json={"text": text, "key": "2"})
    assert talker.get("/api/voice/speech").content == sound * 3, "one file for each sentence"
    assert len(speech.spoken) == 3

    def fail_later(text: str) -> Audio:
        if text.startswith("The tea"):
            raise RuntimeError
        return Audio(b"\0\0" * 10, 22050)

    monkeypatch.setattr(speech, "speak", fail_later)
    answer = talker.get("/api/voice/speech")
    assert (answer.status_code, answer.content) == (200, sound), "what was made is still played"


@pytest.mark.parametrize(
    ("path", "content", "kind", "status"),
    [
        ("rate=16000", b"ab", "text/plain", 403),
        ("rate=16000", b"ab", "application/json", 400),
        ("rate=16000", b"abc", "audio/l16", 400),
        ("rate=16000", b"", "audio/l16", 400),
        ("rate=5", b"ab", "audio/l16", 400),
        ("rate=x", b"ab", "audio/l16", 400),
        ("rate=16000", b"a" * (LARGEST_RECORDING + 2), "audio/l16", 413),
    ],
)
def test_odd_recordings(
    talker: TestClient, path: str, content: bytes, kind: str, status: int
) -> None:
    headers = {"Content-Type": kind}
    answer = talker.post(f"/api/voice/heard?{path}", content=content, headers=headers)
    assert answer.status_code == status


def test_voice_needs_the_owner_and_the_models(visitor: TestClient, owner: TestClient) -> None:
    answer = owner.post("/api/voice", json={})
    assert (answer.status_code, answer.json()["code"]) == (400, "speech_missing")
    owner.post("/api/logout", json={})
    assert visitor.get("/api/voice/speech").status_code == 401
    assert visitor.post("/api/voice", json={}).status_code == 401


class FakeSenses:
    """Tells voices apart by their first letter, and photos by their first byte."""

    def voice(self, audio: Audio) -> Print:
        return (1.0, 0.0) if audio.samples.startswith(b"P") else (0.0, 1.0)

    def faces(self, photo: bytes) -> list[Print]:
        return [(1.0, 0.0) if photo.startswith(b"P") else (0.0, 1.0)]


@pytest.fixture
def known(tmp_path: Path, clock: FakeClock, speech: FakeSpeech) -> TestClient:
    """A page that can learn who its owner is."""
    modules = Modules(Settings(data_dir=tmp_path / "data"), clock, MODULES)
    modules.migrate()
    check = OwnerCheck(tmp_path / "data", FakeSenses)
    app = create_app(modules, KEY, Router(modules.database, clock), lambda: speech, check)
    client = TestClient(app, base_url=HOME)
    client.post("/api/login", json={"key": KEY})
    return client


def test_only_the_owner_is_answered_once_the_voice_is_known(known: TestClient) -> None:
    assert hear(known, "page, system status.") == "system status."
    recorded = {"Content-Type": "audio/l16"}
    for number in range(SAMPLES):
        path = f"/api/owner/voice?rate=8000&first={'true' if number == 0 else 'false'}"
        answer = known.post(path, content=b"P " * 32000, headers=recorded)
        assert answer.json() == {"left": SAMPLES - 1 - number}
    assert known.get("/api/owner").json() == {"voice": True, "face": False, "samples": SAMPLES}

    assert hear(known, "Page, system status.") == "system status."
    assert over(known, "Page, make it louder") == "make it louder"
    assert over(known, "hey page, make it louder") is None, "only the owner may interrupt"
    assert over(known, "stop") == ""
    # Talk that was not meant for P.A.G.E is nobody's business, whoever it came from.
    assert hear(known, "is anybody there?") is None
    refused = known.post(
        "/api/voice/heard?rate=16000", content=b"page, system status.", headers=recorded
    )
    assert (refused.status_code, refused.json()["code"]) == (403, "not_recognised")

    for number in range(SAMPLES):
        path = f"/api/owner/face?first={'true' if number == 0 else 'false'}"
        answer = known.post(path, content=b"Photo", headers={"Content-Type": "image/jpeg"})
        assert answer.json() == {"left": SAMPLES - 1 - number}
    path = "/api/voice/heard?rate=16000&photo=5"
    answer = known.post(path, content=b"Page, system status.Photo", headers=recorded)
    assert answer.json() == {"said": "system status."}, "the photo is not part of the sound"

    assert known.post("/api/owner/forget", json={}).status_code == 200
    assert hear(known, "page, system status.") == "system status."


def test_odd_photos_and_lessons(known: TestClient, owner: TestClient) -> None:
    def send(path: str, content: bytes, kind: str) -> int:
        return known.post(path, content=content, headers={"Content-Type": kind}).status_code

    assert send("/api/voice/heard?rate=16000&photo=9", b"Page", "audio/l16") == 400
    assert send("/api/owner/voice?rate=16000", b"ab", "image/jpeg") == 400
    assert send("/api/owner/face", b"ab", "audio/l16") == 400
    assert send("/api/owner/face", b"a" * (LARGEST_PHOTO + 1), "image/jpeg") == 413
    assert owner.get("/api/owner").json()["code"] == "recognition_missing"
    known.post("/api/logout", json={})
    for path in ("voice", "face", "forget"):
        assert known.post(f"/api/owner/{path}", json={}).status_code == 401
    assert known.get("/api/owner").status_code == 401


def test_an_approval_is_read_out_and_waits_for_a_click() -> None:
    chat = ChatView([], False, "", Approval("1", "Delete the tea."), 0)
    assert latest_answer(chat) == "I need your approval on the screen. Delete the tea."
