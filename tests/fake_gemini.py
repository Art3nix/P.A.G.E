"""A stand-in for Google's Gemini API that speaks its chat interface over real HTTP.

It is as strict as the real one about what the tests can get wrong: the order of calls and results,
and the receipts of tool calls.
"""

import json
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

KEY = "invented-key-for-tests-only"
FOREIGN = "skip_thought_signature_validator"

type Json = dict[str, Any]
type Reply = Sequence[Json]


def says(*pieces: str) -> Reply:
    chunks: list[Json] = [{"candidates": [{"content": {"parts": [{"text": x}]}}]} for x in pieces]
    chunks.insert(
        0, {"candidates": [{"content": {"parts": [{"text": "Let me think", "thought": True}]}}]}
    )
    ending = [{"text": "", "thoughtSignature": "for-the-text"}]
    chunks.append({"candidates": [{"content": {"parts": ending}, "finishReason": "STOP"}]})
    return chunks


def calls(*wanted: tuple[str, Mapping[str, object]]) -> Reply:
    parts: list[Json] = [
        {"functionCall": {"id": f"call-{index}", "name": name, "args": given}}
        for index, (name, given) in enumerate(wanted)
    ]
    parts[0]["thoughtSignature"] = "receipt"
    return [{"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]}]


def quota(kind: str, value: int | None = None, delay: str | None = None) -> Json:
    violation: Json = {"quotaId": f"GenerateRequests{kind}PerProjectPerModel-FreeTier"}
    if value is not None:
        violation["quotaValue"] = str(value)
    details: list[Json] = [{"@type": "QuotaFailure", "violations": [violation]}]
    if delay is not None:
        details.append({"@type": "RetryInfo", "retryDelay": delay})
    return {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": details}}


class FakeGemini:
    def __init__(self) -> None:
        self.replies: list[Reply] = []
        self.requests: list[Json] = []
        self.models: list[str] = []
        self.refusal: tuple[int, Json] | None = None
        self.url = ""

    def answer(self, path: str, key: str | None, request: Json) -> tuple[int, Reply | Json]:
        if key != KEY:
            detail = {"reason": "API_KEY_INVALID"}
            return 400, {"error": {"code": 400, "details": [detail]}}
        self.requests.append(request)
        self.models.append(path.removeprefix("/v1beta/models/").split(":")[0])
        if self.refusal is not None:
            return self.refusal
        problem = check(request["contents"])
        if problem:
            return 400, {"error": {"code": 400, "message": problem}}
        return 200, self.replies.pop(0)

    def heard(self) -> str:
        """Everything that ever left for the cloud."""
        return json.dumps(self.requests)


def check(contents: list[Json]) -> str | None:
    """Return what the real service would object to."""
    for index, content in enumerate(contents):
        asked = [part for part in content["parts"] if "functionCall" in part]
        if not asked:
            continue
        if asked[0].get("thoughtSignature") not in {"receipt", FOREIGN}:
            return "a function call has no thought signature"
        after: list[Json] = contents[index + 1]["parts"] if index + 1 < len(contents) else []
        answered: list[Json] = [
            part["functionResponse"] for part in after if "functionResponse" in part
        ]
        if [item["name"] for item in answered] != [part["functionCall"]["name"] for part in asked]:
            return "calls and responses do not match"
        if [item.get("id") for item in answered] != [
            part["functionCall"].get("id") for part in asked
        ]:
            return "the ids of calls and responses do not match"
    return None


@contextmanager
def gemini(fake: FakeGemini) -> Generator[FakeGemini]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status, answer = fake.answer(self.path, self.headers["x-goog-api-key"], request)
            self.send_response(status)
            self.end_headers()
            if isinstance(answer, dict):
                self.wfile.write(json.dumps(answer).encode())
                return
            for chunk in answer:
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\r\n\r\n")

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    fake.url = f"http://127.0.0.1:{server.server_port}"
    thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
