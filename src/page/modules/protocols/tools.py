"""The tools for protocols. The name of a protocol runs it without a model."""

from page.core.phrases import Phrase, Text
from page.core.registry import Access, Registry, Tool
from page.modules.protocols.models import (
    ChosenProtocol,
    DefineProtocol,
    NoInput,
    Protocol,
    ProtocolList,
    ProtocolRun,
    RunProtocol,
    Said,
    SaveProtocol,
    Say,
)
from page.modules.protocols.service import RUN, ProtocolService


def add_tools(registry: Registry, service: ProtocolService) -> None:
    read, add, approve = Access.READ, Access.ADD, Access.NEEDS_APPROVAL
    registry.add_tool(
        Tool(
            "protocols_list",
            "List the protocols: routines with a name that do several things at once.",
            read,
            NoInput,
            service.overview,
        )
    )
    registry.add_tool(
        Tool(
            "protocols_sentences",
            "List the kinds of sentences that can be steps of a protocol.",
            read,
            NoInput,
            service.sentences,
        )
    )
    registry.add_tool(
        # Private, because its steps can read out the calendar and more.
        Tool(
            RUN,
            "Run a protocol by its name.",
            add,
            RunProtocol,
            service.run,
            private=True,
        )
    )
    registry.add_tool(
        Tool(
            "protocols_save",
            "Save a new protocol. Look at protocols_sentences first.",
            add,
            SaveProtocol,
            service.save,
        )
    )
    registry.add_tool(
        Tool(
            "protocols_define",
            "Save a new protocol from one line of text.",
            add,
            DefineProtocol,
            service.define,
        )
    )
    registry.add_tool(
        Tool(
            "protocols_change",
            "Replace the steps of a protocol.",
            approve,
            SaveProtocol,
            service.change,
            service.describe_change,
        )
    )
    registry.add_tool(
        Tool(
            "protocols_delete",
            "Delete a protocol.",
            approve,
            ChosenProtocol,
            service.delete,
            service.describe_delete,
        )
    )
    registry.add_tool(Tool("protocols_say", "Say a fixed sentence.", read, Say, service.say))
    registry.add_shortcuts(service.shortcuts, _ran)
    registry.add_phrase(
        Phrase(
            "protocols_list",
            ("(show|list) [me] [my|the|all] protocols", "what protocols (do you know|are there)"),
            _listed,
            "show my protocols",
        )
    )
    registry.add_phrase(
        Phrase(
            "protocols_define",
            ("[a] new protocol {definition}",),
            _saved,
            "new protocol tea time: say The kettle is on",
            {"definition": Text()},
        )
    )
    registry.add_phrase(
        Phrase("protocols_say", ("say {text}",), _said, "say Welcome back", {"text": Text()})
    )


def _ran(result: ProtocolRun) -> str:
    return "\n\n".join(
        step.text if step.worked else f"“{step.sentence}” did not work: {step.text}"
        for step in result.steps
    )


def _listed(found: ProtocolList) -> str:
    lines = [
        f"- {item.name}: {item.description or '; '.join(item.steps)}" for item in found.protocols
    ]
    return "\n".join(lines) or "There are no protocols yet."


def _saved(protocol: Protocol) -> str:
    count = len(protocol.steps)
    steps = "1 step" if count == 1 else f"{count} steps"
    return f"Saved the protocol “{protocol.name}” with {steps}. Say its name to run it."


def _said(result: Said) -> str:
    # The sentence patterns drop the full stop.
    return f"{result.text}." if result.text[-1:].isalnum() else result.text
