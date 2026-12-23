"""The machine module: how this computer and its long jobs are doing."""

from datetime import timedelta
from importlib.resources import files

from page.core.ports import Machine
from page.core.registry import Job, Registry
from page.modules.machine.cli import add_command
from page.modules.machine.repository import SqliteWatches
from page.modules.machine.service import MachineService
from page.modules.machine.tools import add_tools


def register(registry: Registry, machine: Machine) -> None:
    registry.set_topic(
        "the computer's health, long calculations, backups",
        "computer machine laptop server disk memory processor graphics battery "
        "job jobs calculation simulation running backup",
    )
    context = registry.context
    service = MachineService(
        machine,
        SqliteWatches(context.database),
        context.clock,
        context.settings.zone,
        context.back_up,
    )
    registry.add_migrations(files("page.modules.machine") / "migrations")
    add_tools(registry, service)
    add_command(registry, service)
    registry.add_job(Job("machine_look", service.look, every=timedelta(minutes=1)))
    registry.add_signals(
        service.signals,
        {"done": "a long job has finished", "stuck": "a long job may be stuck"},
    )
    registry.add_tile(service.tile)
