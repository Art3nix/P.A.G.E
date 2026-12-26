"""One question and its answer, on top of the chat that the web page also uses.

`Chat` keeps a list of lines for a page that looks again and again. Discord needs each line once, so
this waits for the work to finish and returns only what was added.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from page.core.chat import Approval, Chat, Line, Who
from page.core.modules import Modules

_PRIVATE = re.compile(
    r"(?:turn |switch )?"
    r"(?:private(?: mode)? (?P<after>on|off)|(?P<before>on|off) private(?: mode)?)"
)


@dataclass(frozen=True)
class Answer:
    lines: list[Line]
    approval: Approval | None
    """A call that now waits for the owner."""

    @property
    def text(self) -> str:
        """What P.A.G.E says, without the notes about tools."""
        return "\n\n".join(line.text for line in self.lines if line.who is not Who.TOOL)

    @property
    def model(self) -> str | None:
        """The model that answered, if one did."""
        route = self.lines[-1].route if self.lines else None
        return None if route == "instant" else route

    @property
    def tools(self) -> list[str]:
        return [line.text for line in self.lines if line.who is Who.TOOL]


def run_now(work: Callable[[], None]) -> None:
    """How `Chat` must start its work here: the bot already calls it from a thread."""
    work()


class Conversation:
    """The conversation on Discord. `ask` and `decide` take as long as the model does."""

    def __init__(self, modules: Modules, chat: Chat) -> None:
        self._modules = modules
        self._chat = chat
        self._shown = 0

    def ask(self, text: str, key: str, *, interrupts: bool = False) -> Answer:
        switch = _PRIVATE.fullmatch(text.strip().rstrip(".!").lower())
        if switch is not None:
            return self._set_private(on=(switch["after"] or switch["before"]) == "on")
        self._modules.refresh()
        self._shown = 0
        self._chat.send(text, key, interrupts=interrupts)
        return self._news()

    def decide(self, approval_id: str, *, approved: bool) -> Answer:
        self._modules.refresh()
        self._chat.decide(approval_id, approved=approved)
        return self._news()

    def stop(self) -> None:
        self._chat.stop()

    def _set_private(self, *, on: bool) -> Answer:
        """What the "Private" box does on the web page. No model is involved."""
        self._chat.set_private(on)
        text = (
            "Private is on. No cloud model sees what follows, but Discord still does. "
            'Say "private off" to end it.'
            if on
            else "Private is off."
        )
        return Answer([Line(Who.PAGE, text, "instant")], None)

    def _news(self) -> Answer:
        """The lines after the owner's last message that were not returned before."""
        view = self._chat.view()
        last = max(index for index, line in enumerate(view.lines) if line.who is Who.OWNER)
        lines = view.lines[last + 1 :]
        new = lines[self._shown :]
        self._shown = len(lines)
        return Answer(new, view.approval)
