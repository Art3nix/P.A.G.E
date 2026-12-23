"""The `page machine` command: says which long jobs to follow.

Only the command line can do this, because it names files on the computer.
"""

import argparse
from pathlib import Path

from pydantic import ValidationError

from page.core.errors import PageError
from page.core.registry import Command, Registry
from page.modules.machine.models import ChosenJob, NoInput, WatchJob
from page.modules.machine.service import MachineService
from page.modules.machine.tools import describe_job


def add_command(registry: Registry, service: MachineService) -> None:
    def run(options: argparse.Namespace) -> str:
        match options.action:
            case "watch":
                try:
                    request = WatchJob(
                        name=options.name,
                        file=str(Path(options.file).absolute()),
                        pattern=options.pattern,
                        total=options.total,
                        done=options.done,
                    )
                except ValidationError as error:
                    reason = error.errors()[0]["msg"].removeprefix("Value error, ")
                    raise PageError("input_invalid", f"That does not work: {reason}.") from None
                return describe_job(service.watch(request))
            case "unwatch":
                service.unwatch(ChosenJob(name=options.name))
                return f"I no longer follow {options.name}."
            case _:
                jobs = service.jobs(NoInput()).jobs
                return "\n".join(map(describe_job, jobs)) or "I am not following any job."

    registry.add_command(Command("machine", "follow long jobs by their logs", _configure, run))


def _configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", required=True, metavar="action")
    actions.add_parser("jobs", help="show how far they are")
    watch = actions.add_parser("watch", help="follow a job")
    watch.add_argument("name")
    watch.add_argument("--file", required=True, help="the log that it writes")
    watch.add_argument(
        "--pattern",
        required=True,
        help="a regular expression with the progress in brackets, such as 'step (\\d+)'",
    )
    watch.add_argument("--total", required=True, type=float, help="the progress at the end")
    watch.add_argument("--done", default="", help="text in the log that means it is over")
    actions.add_parser("unwatch", help="stop following a job").add_argument("name")
