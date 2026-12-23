"""Remembers what went wrong lately, so that a module can look into it.

Everything that fails is already logged, without any private text. This listens to those log records
and adds the place in P.A.G.E's own code. Like the log, it never keeps the text of an exception,
because that can contain private data.

The list lives in the memory of one process. `core/modules.py` hands it to modules as
`Context.failures`.
"""

import logging
import sys
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from traceback import walk_tb
from types import TracebackType

from page.core.logging import IDENTIFIER, LOGGER_NAME

MOST_KEPT = 200
_PACKAGE = Path(__file__).parents[1]


@dataclass(frozen=True)
class Failure:
    action: str
    """What P.A.G.E was doing, such as "tool.ideas_find"."""
    code: str
    """The code of a `PageError`, or the type of the exception after a crash."""
    file: str = ""
    """The file of P.A.G.E where it happened, below `src/page`. Empty if that is not known."""
    function: str = ""
    line: int = 0

    @property
    def crashed(self) -> bool:
        """Whether nobody expected it. Exception types start with a capital, codes do not."""
        return self.code[:1].isupper()


class FailureWatch(logging.Handler):
    """Collects failures from the log, up to a limit."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self._found: deque[Failure] = deque(maxlen=MOST_KEPT)

    def attach(self) -> None:
        """Start to listen. Safe to repeat."""
        logging.getLogger(LOGGER_NAME).addHandler(self)

    def emit(self, record: logging.LogRecord) -> None:
        action, code = getattr(record, "action", None), getattr(record, "error_code", None)
        if not _is_identifier(action) or not _is_identifier(code):
            return
        # A failure is logged where it is caught, so the exception is still at hand.
        file, function, line = _place(sys.exc_info()[2])
        self._found.append(Failure(str(action), str(code), file, function, line))

    def take(self) -> list[Failure]:
        """What failed since the last call, oldest first."""
        found: list[Failure] = []
        while self._found:
            found.append(self._found.popleft())
        return found


def _is_identifier(value: object) -> bool:
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def _place(trace: TracebackType | None) -> tuple[str, str, int]:
    """The innermost line of P.A.G.E's own code that led to the exception."""
    found = ("", "", 0)
    for frame, line in walk_tb(trace):
        path = Path(frame.f_code.co_filename)
        if path.is_relative_to(_PACKAGE):
            found = (path.relative_to(_PACKAGE).as_posix(), frame.f_code.co_name, line)
    return found


FAILURES = FailureWatch()
"""The one list of this process."""
