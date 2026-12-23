"""The web page's server, with the real focus module and a broken one next to it."""

import time
from pathlib import Path

import pytest
from fake_ollama import MODEL, FakeOllama, demo, running
from fakes import FakeClock, source
from pydantic import BaseModel
from starlette.testclient import TestClient

from page.adapters.models.ollama import OllamaProvider
from page.adapters.web import server
from page.adapters.web.server import LARGEST_BODY, create_app
from page.app import MODULES
from page.core.config import Settings
from page.core.modules import Modules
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
