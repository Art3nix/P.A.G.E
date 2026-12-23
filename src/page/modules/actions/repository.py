"""Reads the list of actions from a file in the data folder. P.A.G.E never changes it."""

import json
import os
from pathlib import Path

from pydantic import ValidationError

from page.core.errors import PageError
from page.modules.actions.models import Action, ActionFile

FILE_NAME = "actions.json"
_SYSTEM = "/mnt/c/Windows/System32"
# For P.A.G.E inside Linux on a Windows laptop, where Windows programs can be started by their path.
EXAMPLE = {
    "actions": [
        {
            "name": "lock the laptop",
            "run": [f"{_SYSTEM}/rundll32.exe", "user32.dll,LockWorkStation"],
            "says": "Locked.",
        },
        {
            "name": "mute the sound",
            "run": [
                f"{_SYSTEM}/WindowsPowerShell/v1.0/powershell.exe",
                "-NoProfile",
                "-Command",
                "(New-Object -ComObject WScript.Shell).SendKeys([char]173)",
            ],
            "says": "Silence it is.",
        },
        {
            "name": "sleep the laptop",
            "run": [f"{_SYSTEM}/rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "ask": True,
            "says": "Good night.",
        },
    ]
}


class ActionsInFile:
    def __init__(self, folder: Path) -> None:
        self.path = folder / FILE_NAME

    def all(self) -> list[Action]:
        """The list as it is now, so that a change counts without a restart."""
        try:
            with self.path.open("rb") as file:
                if os.name == "posix" and os.fstat(file.fileno()).st_mode & 0o022:
                    raise PageError(
                        "actions_unsafe",
                        f"Other users can change {self.path}. Run: chmod 600 {self.path}",
                    )
                return ActionFile.model_validate_json(file.read()).actions
        except FileNotFoundError:
            return []
        except ValidationError as error:
            place = ".".join(str(part) for part in error.errors()[0]["loc"]) or "the file"
            raise PageError(
                "actions_invalid", f"{self.path} has a mistake at {place}. Nothing can run."
            ) from None
        except OSError:
            raise PageError("actions_unreadable", f"{self.path} cannot be read.") from None

    def write_example(self) -> None:
        """Create the file with a few examples. Never replaces one."""
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(json.dumps(EXAMPLE, indent=2) + "\n")
        except FileExistsError:
            raise PageError("actions_exist", f"{self.path} exists already.") from None
        except OSError:
            raise PageError("actions_unwritable", f"Cannot write {self.path}.") from None
