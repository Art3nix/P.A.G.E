"""Talks to Ollama, which runs a model on hardware that the owner controls."""

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing

from pydantic import BaseModel, Field, ValidationError

from page.adapters.models.stream import Service
from page.core.errors import PageError
from page.core.provider import Message, Role, Stop, ToolCall, ToolSpec

SILENCE_SECONDS = 180
"""How long the model may say nothing. A slow computer needs time to read a long conversation."""
CONTEXT_TOKENS = 8192
_KEEP_LOADED = "30m"
_LONGEST_ANSWER = 50_000
_END_OF_REASONING = "</think>"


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
        self._service = Service("Ollama", url, _refusal)
        self._model = model if ":" in model else f"{model}:latest"
        self._answers_directly = False
        """Whether the last text came without reasoning, so that the next one can be shown live."""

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
        return self._answer([_message(message) for message in messages], tools, stop, on_text)

    def look(self, instructions: str, question: str, picture: str) -> str:
        """Answer a question about a picture, given in Base64. Needs a model that can see."""
        messages: list[Mapping[str, object]] = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": question, "images": [picture]},
        ]
        return self._answer(messages, [], Stop(), lambda _: None).text

    def _answer(
        self,
        messages: Sequence[Mapping[str, object]],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        self.require_local_model()
        request = {
            "model": self._model,
            "messages": messages,
            "tools": [_tool(tool) for tool in tools],
            "stream": True,
            # Thinking makes a small model on an ordinary processor far too slow. Some models, such
            # as qwen3:4b, think anyway, and then their reasoning comes as part of the text.
            "think": False,
            "keep_alive": _KEEP_LOADED,
            "options": {"num_ctx": CONTEXT_TOKENS},
        }
        text = ""
        show_live, reasoned = self._answers_directly, False
        calls: list[ToolCall] = []
        for chunk in self._stream("/api/chat", request, stop):
            if new := chunk.message.content:
                if not reasoned and _END_OF_REASONING in text + new:
                    # The opening tag is often missing, so everything before this is reasoning.
                    new = (text + new).partition(_END_OF_REASONING)[2]
                    text, show_live, reasoned = "", True, True
                if reasoned and not text:
                    new = new.lstrip()
                text += new
                if show_live and new:
                    on_text(new)
            for call in chunk.message.tool_calls or ():
                calls.append(ToolCall(call.function.name, call.function.arguments))
            if len(text) > _LONGEST_ANSWER:
                raise PageError("model_failed", "The model does not stop writing.")
        if (text or reasoned) and not stop.requested:
            self._answers_directly = not reasoned
        if text and not show_live:
            on_text(text)
        return Message(Role.MODEL, text, tuple(calls))

    def require_local_model(self) -> None:
        """Raise PageError unless Ollama answers, has the model and runs it here.

        Ollama can also use its own cloud. Refuse that before sending any private text.
        """
        try:
            installed = _InstalledList.model_validate_json(self._service.get("/api/tags")).models
        except ValidationError:
            raise self._service.unexpected() from None
        found = next((model for model in installed if model.name == self._model), None)
        if found is None:
            raise PageError("model_missing", f"Ollama does not have the model {self._model}.")
        if found.remote_host or self._model.endswith("cloud"):
            raise PageError("model_not_local", f"{self._model} runs in a cloud, not in Ollama.")

    def _stream(self, path: str, request: object, stop: Stop) -> Iterator[_Chunk]:
        """Yield the answer piece by piece, and fail if it ends too early."""
        with closing(self._service.lines(path, request, stop, SILENCE_SECONDS)) as lines:
            for line in lines:
                try:
                    chunk = _Chunk.model_validate_json(line)
                except ValidationError:
                    raise self._service.unexpected() from None
                if chunk.error is not None:
                    raise PageError("model_failed", "Ollama could not finish the answer.")
                yield chunk
                if chunk.done:
                    return
        if not stop.requested:
            raise self._service.cut_off()


def _refusal(status: int, body: bytes) -> PageError:
    if status == 400 and b"context" in body:
        return PageError("model_full", "That is too long for the local model. Start a new chat.")
    return PageError("model_failed", f"Ollama refused the request (status {status}).")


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
