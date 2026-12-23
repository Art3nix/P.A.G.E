"""The machine tools, and the sentences that run them without a model."""

from page.core.phrases import Phrase
from page.core.registry import Access, Registry, Tool
from page.modules.machine.models import BackupMade, JobList, JobStatus, MachineStatus, NoInput
from page.modules.machine.service import MachineService


def add_tools(registry: Registry, service: MachineService) -> None:
    registry.add_tool(
        Tool(
            "machine_status",
            "How the computer that P.A.G.E runs on is doing: load, memory, disk, graphics card, and"
            " long jobs.",
            Access.READ,
            NoInput,
            service.status,
        )
    )
    registry.add_tool(
        Tool(
            "machine_jobs",
            "How far the long jobs are, such as calculations, and how long they still take.",
            Access.READ,
            NoInput,
            service.jobs,
        )
    )
    registry.add_tool(
        Tool(
            "machine_back_up",
            "Make a backup of everything that P.A.G.E knows.",
            Access.ADD,
            NoInput,
            service.back_up,
        )
    )
    registry.add_phrase(
        Phrase(
            "machine_status",
            (
                "(system|machine|computer) status",
                "how is (the|my|your) (computer|machine|system|server) [doing]",
                "run [a] diagnostics",
            ),
            _status,
            "system status",
        )
    )
    registry.add_phrase(
        Phrase(
            "machine_jobs",
            (
                "how (are|is) (the|my) [long] (jobs|job|calculation|calculations) [doing]",
                "how far (are|is) (the|my) [long] (jobs|job|calculation|calculations)",
                "show [me] [my] jobs",
            ),
            _jobs,
            "how are my jobs",
        )
    )
    registry.add_phrase(
        Phrase(
            "machine_back_up",
            ("(make|create) a backup", "back (yourself|everything) up", "back up everything"),
            _backed_up,
            "make a backup",
        )
    )


def describe_job(job: JobStatus) -> str:
    return f"{job.name}: {job.text}."


def _status(status: MachineStatus) -> str:
    return "\n".join([*status.warnings, *status.lines, *map(describe_job, status.jobs)])


def _jobs(found: JobList) -> str:
    return "\n".join(map(describe_job, found.jobs)) or "I am not following any job."


def _backed_up(backup: BackupMade) -> str:
    return f"Done. The backup is called {backup.file}."
