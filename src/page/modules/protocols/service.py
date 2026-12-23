"""The logic of protocols: several sentences under one name.

A step is a sentence that the owner could also type, and that P.A.G.E understands without a model.
So a protocol does the same thing every time, and it can never do anything that needs approval,
because no such sentence exists. If a step fails, the others still run, and the answer says so.
"""

from datetime import datetime
from typing import Protocol as Interface

from page.core.errors import PageError
from page.core.instant import plain_name
from page.core.ports import Clock
from page.core.registry import Context, Sentences, Shortcut
from page.modules.protocols.models import (
    ChosenProtocol,
    DefineProtocol,
    Deleted,
    NoInput,
    Protocol,
    ProtocolList,
    ProtocolRun,
    RunProtocol,
    Said,
    SaveProtocol,
    Say,
    SentenceList,
    StepResult,
)

RUN = "protocols_run"
MOST_PROTOCOLS = 50


class Protocols(Interface):
    """Where protocols are kept."""

    def all(self) -> list[Protocol]: ...

    def add(self, protocol: Protocol, now: datetime) -> bool:
        """False if the name is taken."""
        ...

    def replace(self, protocol: Protocol) -> None: ...

    def delete(self, name: str) -> None: ...


class ProtocolService:
    def __init__(self, protocols: Protocols, clock: Clock, context: Context) -> None:
        self._protocols = protocols
        self._clock = clock
        self._context = context

    def overview(self, request: NoInput) -> ProtocolList:
        del request
        return ProtocolList(protocols=self._protocols.all())

    def sentences(self, request: NoInput) -> SentenceList:
        """An example of every kind of sentence that can be a step now."""
        del request
        route = self._route()
        return SentenceList(
            sentences=[item for item in route.examples() if route.tool_for(item) != RUN]
        )

    def run(self, request: RunProtocol) -> ProtocolRun:
        protocol = self._get(request.name)
        route = self._route()
        return ProtocolRun(
            name=protocol.name,
            steps=[
                self._do(route, sentence, number, request)
                for number, sentence in enumerate(protocol.steps, 1)
            ],
        )

    def save(self, request: SaveProtocol) -> Protocol:
        """Add a new protocol. Saving the same one again is fine."""
        protocol = self._checked(request)
        known = self._protocols.all()
        if protocol in known:
            return protocol
        if len(known) >= MOST_PROTOCOLS:
            raise PageError("protocols_full", f"There are {MOST_PROTOCOLS} protocols already.")
        if not self._protocols.add(protocol, self._clock.now()):
            raise PageError(
                "protocol_exists",
                f"There is already a protocol called {request.name}. Changing it needs the owner's"
                " approval: use protocols_change.",
            )
        return protocol

    def define(self, request: DefineProtocol) -> Protocol:
        """Add a protocol from one line, such as "movie night: mute the sound; system status"."""
        name, colon, rest = request.definition.partition(":")
        steps = [step.strip() for step in rest.replace("\n", ";").split(";") if step.strip()]
        if not colon or not steps:
            raise PageError(
                "protocol_unclear", "Write it like this: new protocol NAME: first step; second step"
            )
        return self.save(SaveProtocol(name=name, steps=steps))

    def change(self, request: SaveProtocol) -> Protocol:
        self._get(request.name)
        protocol = self._checked(request)
        self._protocols.replace(protocol)
        return protocol

    def describe_change(self, request: SaveProtocol) -> str:
        old, new = self._get(request.name), self._checked(request)
        return (
            f"Change the protocol “{old.name}”.\n\nBefore:\n{_numbered(old)}\n\n"
            f"After:\n{_numbered(new)}"
        )

    def delete(self, request: ChosenProtocol) -> Deleted:
        """Delete a protocol. Deleting it again is fine."""
        self._protocols.delete(request.name)
        return Deleted(name=request.name)

    def describe_delete(self, request: ChosenProtocol) -> str:
        protocol = self._get(request.name)
        return f"Delete the protocol “{protocol.name}”:\n{_numbered(protocol)}"

    def say(self, request: Say) -> Said:
        return Said(text=request.text)

    def shortcuts(self) -> list[Shortcut]:
        return [Shortcut(item.name, RUN, {"name": item.name}) for item in self._protocols.all()]

    def _do(self, route: Sentences, sentence: str, number: int, request: RunProtocol) -> StepResult:
        # Looked up again each time: since it was saved, a protocol with this name may have come.
        tool = route.tool_for(sentence)
        if tool is None:
            text = "I don't understand this step now. Is its module on?"
            return StepResult(sentence=sentence, worked=False, text=text)
        if tool == RUN:
            text = "A protocol cannot start a protocol."
            return StepResult(sentence=sentence, worked=False, text=text)
        key = None if request.request_key is None else f"{request.request_key}-{number}"[-100:]
        try:
            reply = route.answer(sentence, key, private=request.private)
        except PageError as error:
            return StepResult(sentence=sentence, worked=False, text=error.message)
        return StepResult(sentence=sentence, worked=True, text=reply.text)

    def _checked(self, request: SaveProtocol) -> Protocol:
        """Refuse a step that would never work, and say which."""
        route = self._route()
        own = plain_name(request.name)
        for step in request.steps:
            tool = route.tool_for(step)
            if tool == RUN or plain_name(step) == own:
                raise PageError(
                    "protocol_nested", f"“{step}” is a protocol, and those cannot start each other."
                )
            if tool is None:
                raise PageError(
                    "protocol_step_unknown",
                    f"I don't understand the step “{step}” without a model. The tool"
                    " protocols_sentences lists what works.",
                )
        return Protocol(name=request.name, description=request.description, steps=request.steps)

    def _get(self, name: str) -> Protocol:
        wanted = plain_name(name).removesuffix(" protocol")
        for protocol in self._protocols.all():
            if plain_name(protocol.name) in {wanted, plain_name(name)}:
                return protocol
        names = ", ".join(item.name for item in self._protocols.all())
        raise PageError("protocol_unknown", f"There is no protocol called {name}. I know: {names}.")

    def _route(self) -> Sentences:
        route = self._context.sentences()
        if route is None:
            raise PageError("protocols_unavailable", "Protocols do not work here.")
        return route


def _numbered(protocol: Protocol) -> str:
    return "\n".join(f"{number}. {step}" for number, step in enumerate(protocol.steps, 1))
