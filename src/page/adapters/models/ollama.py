"""Talks to Ollama, which runs a model on hardware that the owner controls."""

import json
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPResponse, HTTPSConnection
from socket import SHUT_RDWR, socket
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from page.core.errors import PageError
from page.core.provider import Message, Role, Stop, ToolCall, ToolSpec

SILENCE_SECONDS = 180
"""How long the model may say nothing. A slow computer needs time to read a long conversation."""
TIME_LIMIT_SECONDS = 600
CONTEXT_TOKENS = 8192
_CONNECT_SECONDS = 5
_KEEP_LOADED = "30m"
_LONGEST_LINE = 1024 * 1024
_LONGEST_ANSWER = 50_000


class _Function(BaseModel):
    name: str
    arguments: dict[str, object] = Field(default_factory=dict[str, object])


class _Call(BaseModel):
    function: _Function


class _Reply(BaseModel):
    content: str = ""
    tool_calls: list[_Call] | None = None


class _Chunk(BaseModel):
    message: _Reply = _Reply()
    done: bool = False
    error: str | None = None


class _Installed(BaseModel):
    name: str
    remote_host: str | None = None


class _InstalledList(BaseModel):
    models: list[_Installed]


class OllamaProvider:
    def __init__(self, url: str, model: str) -> None:
        self._url = urlsplit(url)
        self._model = model if ":" in model else f"{model}:latest"

    @property
    def label(self) -> str:
        return f"local, {self._model.removesuffix(':latest')}"

    def ask(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        self._require_local_model()
        request = {
            "model": self._model,
            "messages": [_message(message) for message in messages],
            "tools": [_tool(tool) for tool in tools],
            "stream": True,
            # Thinking makes a small model on an ordinary processor far too slow.
            "think": False,
            "keep_alive": _KEEP_LOADED,
            "options": {"num_ctx": CONTEXT_TOKENS},
        }
        text = ""
        calls: list[ToolCall] = []
        for chunk in self._stream("/api/chat", request, stop):
            if chunk.message.content:
                text += chunk.message.content
                on_text(chunk.message.content)
            for call in chunk.message.tool_calls or ():
                calls.append(ToolCall(call.function.name, call.function.arguments))
            if len(text) > _LONGEST_ANSWER:
                raise PageError("model_failed", "The model does not stop writing.")
        return Message(Role.MODEL, text, tuple(calls))

    def _require_local_model(self) -> None:
        """Ollama can also use its own cloud. Refuse that before sending any private text."""
        connection = self._connect(_CONNECT_SECONDS)
        with closing(connection):
            try:
                connection.request("GET", "/api/tags")
                body = _checked(connection.getresponse()).read(_LONGEST_LINE)
                installed = _InstalledList.model_validate_json(body).models
            except ValidationError:
                raise _unexpected() from None
            except (OSError, HTTPException):
                raise _unreachable() from None
        found = next((model for model in installed if model.name == self._model), None)
        if found is None:
            raise PageError("model_missing", f"Ollama does not have the model {self._model}.")
        if found.remote_host or self._model.endswith("cloud"):
            raise PageError("model_not_local", f"{self._model} runs in a cloud, not in Ollama.")

    def _stream(self, path: str, request: object, stop: Stop) -> Iterator[_Chunk]:
        """Yield the answer piece by piece, and fail if it ends too early."""
        deadline = time.monotonic() + TIME_LIMIT_SECONDS
        connection = self._connect(_CONNECT_SECONDS)
        with closing(connection):
            try:
                connection.connect()
                opened: socket = connection.sock
                opened.settimeout(SILENCE_SECONDS)
                stop.on_request(lambda: _hang_up(opened))
                body = json.dumps(request).encode()
                connection.request("POST", path, body, {"Content-Type": "application/json"})
                response = _checked(connection.getresponse())
                while line := response.readline(_LONGEST_LINE):
                    chunk = _Chunk.model_validate_json(line)
                    if chunk.error is not None:
                        raise PageError("model_failed", "Ollama could not finish the answer.")
                    yield chunk
                    if chunk.done or stop.requested:
                        return
                    if time.monotonic() > deadline:
                        raise PageError("model_slow", "The model took too long.")
            except TimeoutError:
                raise PageError("model_slow", "The model took too long.") from None
            except ValidationError:
                raise _unexpected() from None
            except (OSError, HTTPException):
                if stop.requested:
                    return
                raise _unreachable() from None
        if not stop.requested:
            raise PageError("model_failed", "Ollama stopped in the middle of the answer.")

    def _connect(self, timeout: float) -> HTTPConnection:
        kind = HTTPSConnection if self._url.scheme == "https" else HTTPConnection
        return kind(self._url.hostname or "", self._url.port, timeout=timeout)


def _hang_up(opened: socket) -> None:
    """Wake a thread that waits for the model. Ollama then stops working on the answer too."""
    try:
        opened.shutdown(SHUT_RDWR)
    except OSError:
        return  # It was closed already.


def _checked(response: HTTPResponse) -> HTTPResponse:
    if response.status != 200:
        raise PageError("model_failed", f"Ollama refused the request (status {response.status}).")
    return response


def _unreachable() -> PageError:
    return PageError("model_unreachable", "Ollama cannot be reached. Is it running?")


def _unexpected() -> PageError:
    return PageError("model_failed", "Ollama sent something unexpected.")


def _message(message: Message) -> Mapping[str, object]:
    result: dict[str, object] = {"role": message.role.value, "content": message.text}
    if message.calls:
        result["tool_calls"] = [
            {"function": {"name": call.name, "arguments": dict(call.arguments)}}
            for call in message.calls
        ]
    if message.tool is not None:
        result["tool_name"] = message.tool
    return result


def _tool(tool: ToolSpec) -> Mapping[str, object]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": dict(tool.parameters),
        },
    }
