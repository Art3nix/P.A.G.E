"""A tiny module that follows the module contract. It exists only to test the foundation."""

from argparse import ArgumentParser
from importlib.resources import files

from page.core.registry import Access, Command, Job, Registry, Tool
from sample.models import AddGreeting, Greeting
from sample.repository import SqliteGreetings
from sample.service import GreetingService


class _SilentNotifier:
    def send(self, text: str) -> None:
        del text


def _configure_greet(parser: ArgumentParser) -> None:
    parser.add_argument("name")


def register(registry: Registry) -> None:
    context = registry.context
    service = GreetingService(SqliteGreetings(context.database), context.clock, _SilentNotifier())
    registry.add_migrations("sample", files("sample") / "migrations")
    registry.add_tool(
        Tool("greeting_add", "Save a greeting.", Access.ADD, AddGreeting, service.add)
    )
    registry.add_command(
        Command(
            name="greet",
            help="save a greeting",
            configure=_configure_greet,
            run=lambda options: service.add(AddGreeting(name=options.name)).text,
        )
    )
    registry.add_job(Job("greeting_announce", service.announce))


__all__ = ["Greeting", "register"]
