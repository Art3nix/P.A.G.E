"""Structured logs that cannot carry private text.

A log line holds only the time, level, action, duration, status and error code. The formatter drops
everything else, including the message, so a careless `logger.info(note_text)` leaks nothing.
"""

import json
import logging
import re
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TextIO

from page.core.errors import PageError

LOGGER_NAME = "page"
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,63}")
"""The form of everything that may be logged. No sentence has it."""


class SafeFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "action": _identifier(getattr(record, "action", None)) or "unstructured",
            "status": _identifier(getattr(record, "status", None)) or "unknown",
        }
        duration = getattr(record, "duration_ms", None)
        if isinstance(duration, int):
            line["duration_ms"] = duration
        error_code = _identifier(getattr(record, "error_code", None))
        if error_code:
            line["error_code"] = error_code
        return json.dumps(line)


def _identifier(value: object) -> str | None:
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else None


def configure_logging(level: str, stream: TextIO | None = None) -> None:
    """Send all logs, including those of libraries, through the safe formatter to stderr."""
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(SafeFormatter())
    # A log that cannot be written must never stop the work, or print the record that failed.
    logging.raiseExceptions = False
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.WARNING)
    logging.getLogger(LOGGER_NAME).setLevel(level)


def log_failure(action: str, error_code: str) -> None:
    """Log one failure that is not part of a running action."""
    fields = {"action": action, "status": "failed", "error_code": error_code}
    logging.getLogger(LOGGER_NAME).warning("", extra=fields)


@contextmanager
def logged_action(action: str) -> Generator[None]:
    """Log how an action ended. Errors are logged by code only, then passed on."""
    logger = logging.getLogger(LOGGER_NAME)
    started = time.monotonic()

    def fields(status: str, error_code: str | None = None) -> dict[str, object]:
        duration = round((time.monotonic() - started) * 1000)
        return {
            "action": action,
            "duration_ms": duration,
            "status": status,
            "error_code": error_code,
        }

    try:
        yield
    except PageError as error:
        logger.warning("", extra=fields("failed", error.code))
        raise
    except Exception as error:
        # The type only: exception text can contain private data.
        logger.error("", extra=fields("crashed", type(error).__name__))  # noqa: TRY400
        raise
    logger.info("", extra=fields("ok"))
