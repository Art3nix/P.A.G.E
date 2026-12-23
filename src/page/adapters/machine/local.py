"""Looks at this machine, and starts programs on it."""

import csv
import shutil
import subprocess
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock

import psutil

from page.core.errors import PageError
from page.core.ports import FileEnd, GraphicsCard, Vitals

LONGEST_END = 64 * 1024
START_LIMIT_SECONDS = 20
_CARD_COMMAND = (
    "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
    "--format=csv,noheader,nounits",
)
_CARD_PROGRAMS = ("nvidia-smi", "/usr/lib/wsl/lib/nvidia-smi")
_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
"""Keeps Windows from flashing a black window for each program."""
_CARDS_LAST_SECONDS = 15
"""Asking the graphics card takes a moment, so the answer is used for a while."""


class LocalMachine:
    def __init__(self, folder: Path, card_programs: Sequence[str] = _CARD_PROGRAMS) -> None:
        """`folder` is on the disk that matters: the one with P.A.G.E's data."""
        self._folder = folder
        self._card_program = next(filter(None, map(shutil.which, card_programs)), None)
        self._cards: tuple[GraphicsCard, ...] = ()
        self._cards_at = float("-inf")
        self._lock = Lock()
        # The load is measured from one call to the next, and this is the first.
        psutil.cpu_percent()

    def vitals(self) -> Vitals:
        try:
            disk = psutil.disk_usage(str(self._folder if self._folder.exists() else Path.home()))
            battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
            started = datetime.fromtimestamp(psutil.boot_time(), UTC)
            return Vitals(
                processor=psutil.cpu_percent() / 100,
                memory=psutil.virtual_memory().percent / 100,
                disk=disk.percent / 100,
                disk_free=disk.free,
                running_for=max(timedelta(), datetime.now(UTC) - started),
                cards=self._graphics_cards(),
                battery=None if battery is None else battery.percent / 100,
                plugged_in=battery is None or bool(battery.power_plugged),
            )
        except (OSError, psutil.Error):
            raise PageError("machine_unreadable", "This machine does not say how it is.") from None

    def file_end(self, path: str) -> FileEnd | None:
        file = Path(path)
        try:
            changed = datetime.fromtimestamp(file.stat().st_mtime, UTC)
            with file.open("rb") as opened:
                size = opened.seek(0, 2)
                opened.seek(max(0, size - LONGEST_END))
                return FileEnd(opened.read(LONGEST_END).decode(errors="replace"), changed)
        except OSError:
            return None

    def _graphics_cards(self) -> tuple[GraphicsCard, ...]:
        if self._card_program is None:
            return ()
        with self._lock:
            if time.monotonic() - self._cards_at > _CARDS_LAST_SECONDS:
                self._cards = _read_cards(self._card_program)
                self._cards_at = time.monotonic()
            return self._cards


class LocalStarter:
    def start(self, command: Sequence[str]) -> None:
        try:
            result = subprocess.run(  # noqa: S603 - the owner wrote the command, in a file
                list(command),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=START_LIMIT_SECONDS,
                creationflags=_NO_WINDOW,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise PageError(
                "action_slow", f"It did not end within {START_LIMIT_SECONDS} seconds."
            ) from None
        except (OSError, ValueError):
            raise PageError("action_missing", f"{command[0]} cannot be started here.") from None
        if result.returncode != 0:
            raise PageError("action_failed", f"It ended with the error {result.returncode}.")


def _read_cards(program: str) -> tuple[GraphicsCard, ...]:
    try:
        answer = subprocess.run(  # noqa: S603 - always the same command
            [program, *_CARD_COMMAND],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
            creationflags=_NO_WINDOW,
        ).stdout
        return tuple(
            GraphicsCard(
                name=name.strip(),
                load=float(load) / 100,
                memory=float(used) / float(total),
                temperature=float(warmth),
            )
            for name, load, used, total, warmth in csv.reader(answer.splitlines())
        )
    except (OSError, subprocess.SubprocessError, ValueError, ZeroDivisionError):
        return ()  # A card that does not answer is as good as none.
