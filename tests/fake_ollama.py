"""A stand-in for Ollama that speaks its chat interface over real HTTP.

It gives scripted answers, so the tests need no model. Run `python tests/fake_ollama.py` for one
that a person can chat with: it understands a few loosely worded requests about the focus timer, and
answers "business plan" by starting a project and handing the plan to an agent, which it also plays.
"""

import json
import sys
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

MODEL = "stand-in:latest"

type Request = dict[str, Any]
type Reply = Sequence[dict[str, Any]]
type Brain = Callable[[Request], Reply]


def text(*pieces: str) -> Reply:
    chunks = [{"message": {"role": "assistant", "content": piece}} for piece in pieces]
    return [*chunks, {"message": {"role": "assistant", "content": ""}, "done": True}]


def call(*calls: tuple[str, Mapping[str, object]]) -> Reply:
    wanted = [{"function": {"name": name, "arguments": given}} for name, given in calls]
    message = {"role": "assistant", "content": "", "tool_calls": wanted}
    return [{"message": message}, {"message": {"role": "assistant", "content": ""}, "done": True}]


class FakeOllama:
    """What the server does. Tests change `brain`, and read `requests`."""

    def __init__(self, brain: Brain) -> None:
        self.brain = brain
        self.requests: list[Request] = []
        self.models: list[dict[str, str]] = [{"name": MODEL}]
        self.status = 200
        self.pause = 0.0
        self.url = ""


@contextmanager
def running(fake: FakeOllama, port: int = 0) -> Generator[FakeOllama]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:
            self._send([{"models": fake.models}])

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            fake.requests.append(request)
            self._send(fake.brain(request))

        def _send(self, chunks: Reply) -> None:
            self.send_response(fake.status if self.command == "POST" else 200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for chunk in chunks:
                    time.sleep(fake.pause if self.command == "POST" else 0)
                    line = json.dumps(chunk).encode() + b"\n"
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(line), line))
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                self.close_connection = True  # The client hung up.

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            del format, args

    class Server(ThreadingHTTPServer):
        def handle_error(self, request: object, client_address: object) -> None:
            del request, client_address  # Clients that hang up are part of the tests.

    server = Server(("127.0.0.1", port), Handler)
    fake.url = f"http://127.0.0.1:{server.server_port}"
    thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def demo(request: Request) -> Reply:
    """A few fixed reactions, enough to try the page without a model."""
    last = request["messages"][-1]
    if "Your final answer is saved as a document" in request["messages"][0]["content"]:
        return text("# Business plan: Tea shop\n\n", "This is a stand-in, ", "not a real plan.")
    if last["role"] == "tool":
        result = json.loads(last["content"])
        if "error" in result:
            return text("That ", "did not ", f"work: {result['error']}")
        if last.get("tool_name") == "projects_create":
            task = {"project": result["name"], "instructions": "Write a business plan."}
            return call(("projects_delegate", task))
        if "sessions" in result:
            wanted = [message for message in request["messages"] if message["role"] == "user"][-1]
            if "delete" in wanted["content"] and result["sessions"]:
                return call(("focus_delete", {"session_id": result["sessions"][0]["id"]}))
            return text(f"You had {len(result['sessions'])} sessions today.")
        return text("All ", "right, ", "that ", "is ", "done.")
    question = last["content"].lower()
    if "business plan" in question:
        idea = {"name": "Tea shop", "goal": "Sell tea online."}
        return call(("projects_create", idea))
    if "quick" in question:
        return call(("focus_start", {"minutes": 25}))
    if "delete" in question or "sessions" in question:
        return call(("focus_today", {}))
    return text("I am ", "only a ", "stand-in, ", "so I ", "know ", "very ", "little.")


if __name__ == "__main__":
    stand_in = FakeOllama(demo)
    stand_in.pause = 0.3
    with running(stand_in, 11434):
        sys.stdout.write(f"PAGE_OLLAMA_URL={stand_in.url} PAGE_OLLAMA_MODEL={MODEL}\n")
        sys.stdout.flush()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            sys.stdout.write("Stopped.\n")
