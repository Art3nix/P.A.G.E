"""Talks to Google's Gemini API. Whatever is sent here leaves the owner's hardware."""

import json
import os
import re
import stat
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from page.adapters.models.stream import Service
from page.core.errors import PageError
from page.core.provider import Message, QuotaError, Role, Stop, ToolCall, ToolSpec

KEY_NAME = "gemini-key"
SILENCE_SECONDS = 90
_LONGEST_ANSWER = 50_000
_FOREIGN_CALL = "skip_thought_signature_validator"
"""Google's own marker for a tool call that was not made by a Gemini model."""
_FINISHED = {"STOP", "MAX_TOKENS"}
_NOT_WRITTEN = {"MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL", "MALFORMED_RESPONSE", "OTHER"}
_DEFAULT_WAIT = timedelta(minutes=1)


class _Json(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel)


class _FunctionCall(_Json):
    name: str
    id: str = ""
    args: dict[str, object] = Field(default_factory=dict[str, object])


class _Part(_Json):
    text: str = ""
    thought: bool = False
    thought_signature: str = ""
    function_call: _FunctionCall | None = None


class _Content(_Json):
    parts: list[_Part] = Field(default_factory=list[_Part])


class _Candidate(_Json):
    content: _Content = _Content()
    finish_reason: str | None = None


class _PromptFeedback(_Json):
    block_reason: str | None = None


class _Chunk(_Json):
    candidates: list[_Candidate] = Field(default_factory=list[_Candidate])
    prompt_feedback: _PromptFeedback | None = None


class _Violation(_Json):
    quota_id: str = ""
    quota_value: int | None = None


class _Detail(_Json):
    reason: str = ""
    retry_delay: str = ""
    violations: list[_Violation] = Field(default_factory=list[_Violation])


class _Error(_Json):
    details: list[_Detail] = Field(default_factory=list[_Detail])


class _Refusal(_Json):
    error: _Error


class GeminiProvider:
    def __init__(self, url: str, model: str, key: str) -> None:
        self._model = model
        self._service = Service("Gemini", url, _refusal, {"x-goog-api-key": key})

    @property
    def label(self) -> str:
        return f"cloud, {self._model}"

    def ask(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec],
        stop: Stop,
        on_text: Callable[[str], None],
    ) -> Message:
        request: dict[str, object] = {
            "contents": _contents(messages, self.label),
            # Asks Google not to keep this request in the project's logs.
            "store": False,
        }
        instructions = [{"text": item.text} for item in messages if item.role is Role.SYSTEM]
        if instructions:
            request["systemInstruction"] = {"parts": instructions}
        if tools:
            request["tools"] = [{"functionDeclarations": [_tool(tool) for tool in tools]}]
        text = ""
        calls: list[ToolCall] = []
        for part in self._parts(request, stop):
            if part.function_call is not None:
                call = part.function_call
                calls.append(ToolCall(call.name, call.args, call.id, part.thought_signature))
            elif part.text and not part.thought:
                text += part.text
                on_text(part.text)
            if len(text) > _LONGEST_ANSWER:
                raise PageError("model_failed", "The model does not stop writing.")
        return Message(Role.MODEL, text, tuple(calls))

    def _parts(self, request: object, stop: Stop) -> Iterator[_Part]:
        """Yield the answer piece by piece, and fail if it ends too early."""
        path = f"/v1beta/models/{self._model}:streamGenerateContent?alt=sse"
        with closing(self._service.lines(path, request, stop, SILENCE_SECONDS)) as lines:
            for line in lines:
                if not line.startswith(b"data:"):
                    continue
                try:
                    chunk = _Chunk.model_validate_json(line.removeprefix(b"data:"))
                except ValidationError:
                    raise self._service.unexpected() from None
                if chunk.prompt_feedback and chunk.prompt_feedback.block_reason:
                    raise _declined()
                for candidate in chunk.candidates[:1]:
                    yield from candidate.content.parts
                    if candidate.finish_reason in _FINISHED:
                        return
                    if candidate.finish_reason in _NOT_WRITTEN:
                        raise PageError("model_failed", "Gemini could not finish the answer.")
                    if candidate.finish_reason:
                        raise _declined()
        if not stop.requested:
            raise self._service.cut_off()


def save_key(data_dir: Path, key: str) -> None:
    """Keep the key in a file that only this user can read."""
    key = key.strip()
    if not re.fullmatch(r"[\x21-\x7e]{20,300}", key):
        raise PageError("key_invalid", "That does not look like a Gemini key. Nothing was saved.")
    path = data_dir / KEY_NAME
    fresh = data_dir / f"{KEY_NAME}.new"
    try:
        data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fresh.unlink(missing_ok=True)
        with os.fdopen(os.open(fresh, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            file.write(f"{key}\n")
        fresh.replace(path)
    except OSError:
        raise PageError("key_unavailable", f"Cannot write {path}.") from None


def read_key(data_dir: Path) -> str | None:
    """Return the key, or None if there is none. Refuses one that other users can read."""
    path = data_dir / KEY_NAME
    try:
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise PageError(
                "not_private", f"Other users can read {path}. Run `chmod 600` on it, then retry."
            )
        return path.read_text(encoding="ascii").strip() or None
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        raise PageError("key_unavailable", f"Cannot read {path}.") from None


def _contents(messages: Sequence[Message], label: str) -> list[dict[str, object]]:
    """Turn the conversation into Gemini's form, with all results of one answer together."""
    contents: list[dict[str, object]] = []
    waiting: list[ToolCall] = []
    results: list[object] = []
    for message in messages:
        match message.role:
            case Role.SYSTEM:
                continue
            case Role.OWNER:
                contents.append({"role": "user", "parts": [{"text": message.text}]})
            case Role.MODEL:
                waiting = list(message.calls)
                results = []
                parts: list[object] = [{"text": message.text}] if message.text else []
                parts += _call_parts(message, own=message.origin == label)
                contents.append({"role": "model", "parts": parts})
            case Role.TOOL:
                if not results:
                    contents.append({"role": "user", "parts": results})
                results.append(_result(message, waiting.pop(0) if waiting else None))
    return contents


def _call_parts(message: Message, *, own: bool) -> Iterator[object]:
    for index, call in enumerate(message.calls):
        described: dict[str, object] = {"name": call.name, "args": dict(call.arguments)}
        if call.id:
            described["id"] = call.id
        part: dict[str, object] = {"functionCall": described}
        # Gemini refuses its own calls without their receipt, and wants a marker on foreign ones.
        receipt = call.receipt if own else _FOREIGN_CALL if index == 0 else ""
        if receipt:
            part["thoughtSignature"] = receipt
        yield part


def _result(message: Message, call: ToolCall | None) -> object:
    try:
        content = json.loads(message.text)
    except ValueError:
        content = message.text
    response: dict[str, object] = {
        "name": message.tool,
        "response": content if isinstance(content, dict) else {"result": content},
    }
    if call is not None and call.id:
        response["id"] = call.id
    return {"functionResponse": response}


def _tool(tool: ToolSpec) -> Mapping[str, object]:
    return {
        "name": tool.name,
        "description": tool.description,
        "parametersJsonSchema": dict(tool.parameters),
    }


def _declined() -> PageError:
    return PageError("model_refused", "Gemini declined to answer this.")


def _refusal(status: int, body: bytes) -> PageError:
    try:
        details = _Refusal.model_validate_json(body).error.details
    except ValidationError:
        details = []
    if status == 429:
        return _quota(details)
    if status in {401, 403} or any(detail.reason == "API_KEY_INVALID" for detail in details):
        return PageError("model_key", "Gemini did not accept the key. Set it again.")
    if status == 404:
        return PageError("model_missing", "Gemini does not have that model. Check the settings.")
    return PageError("model_failed", f"Gemini refused the request (status {status}).")


def _quota(details: Sequence[_Detail]) -> QuotaError:
    """Tell the limit of a day from the limit of a minute, as far as Google says which it is."""
    for violation in (item for detail in details for item in detail.violations):
        if "PerDay" in violation.quota_id:
            return QuotaError(None, violation.quota_value)
    for detail in details:
        if found := re.fullmatch(r"(\d{1,5})(?:\.\d+)?s", detail.retry_delay):
            return QuotaError(timedelta(seconds=int(found[1]) + 1))
    return QuotaError(_DEFAULT_WAIT)
