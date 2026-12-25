"""Composition root: the only place that knows every module and every model."""

from collections.abc import Sequence

from page.adapters.models.gemini import GeminiProvider, read_key
from page.adapters.models.ollama import OllamaProvider
from page.core.config import Settings
from page.core.db import Database
from page.core.doctor import Check
from page.core.errors import PageError
from page.core.logging import log_failure
from page.core.modules import ModuleSource, installed
from page.core.ports import Clock, VoiceCall
from page.core.registry import Register, Registry
from page.core.router import Router


def _load_calendar() -> Register:
    """The calendar module, reading iCloud. Imported here, so a problem stays in the module."""
    from page.adapters.calendars.icloud import ICloudCalendar
    from page.modules.calendar import register

    def register_with_icloud(registry: Registry) -> None:
        register(registry, ICloudCalendar(registry.context.settings.data_dir))

    return register_with_icloud


def _load_mail() -> Register:
    """The mail module, reading a mailbox over IMAP."""
    from page.adapters.mail.imap import ImapMailbox
    from page.modules.mail import register

    def register_with_mailbox(registry: Registry) -> None:
        register(registry, ImapMailbox(registry.context.settings.data_dir))

    return register_with_mailbox


def _load_world() -> Register:
    """The world module, reading from the internet."""
    from page.adapters.internet.world import OnlineWorld
    from page.modules.world import register

    def register_with_internet(registry: Registry) -> None:
        register(registry, OnlineWorld())

    return register_with_internet


def _load_machine() -> Register:
    """The machine module, looking at this computer."""
    from page.adapters.machine.local import LocalMachine
    from page.modules.machine import register

    def register_with_machine(registry: Registry) -> None:
        register(registry, LocalMachine(registry.context.settings.data_dir))

    return register_with_machine


def _load_actions() -> Register:
    """The actions module, starting programs on this computer."""
    from page.adapters.machine.local import LocalStarter
    from page.modules.actions import register

    def register_with_starter(registry: Registry) -> None:
        register(registry, LocalStarter())

    return register_with_starter


def _load_files() -> Register:
    """The files module, reading folders of this computer."""
    from page.adapters.files.local import LocalFolders
    from page.modules.files import register

    def register_with_folders(registry: Registry) -> None:
        register(registry, LocalFolders(registry.context.settings.data_dir))

    return register_with_folders


def _load_projects() -> Register:
    """The projects module, with agents that can read the web."""
    from page.adapters.internet.web import OnlineWeb
    from page.modules.projects import register

    def register_with_web(registry: Registry) -> None:
        register(registry, OnlineWeb(registry.context.settings.data_dir))

    return register_with_web


def _load_repair() -> Register:
    """The repair module, reading P.A.G.E's own source code."""
    from page.adapters.machine.own_code import InstalledCode
    from page.modules.repair import register

    def register_with_code(registry: Registry) -> None:
        register(registry, InstalledCode())

    return register_with_code


# One line per module: the name of its folder in page/modules.
MODULES: tuple[ModuleSource, ...] = (
    ModuleSource("calendar", _load_calendar),
    ModuleSource("mail", _load_mail),
    installed("briefing"),
    installed("memory"),
    ModuleSource("files", _load_files),
    ModuleSource("world", _load_world),
    ModuleSource("machine", _load_machine),
    ModuleSource("actions", _load_actions),
    installed("laptop"),
    installed("reminders"),
    installed("ideas"),
    installed("brainstorm"),
    installed("advisor"),
    installed("protocols"),
    installed("initiative"),
    installed("schedules"),
    ModuleSource("projects", _load_projects),
    ModuleSource("repair", _load_repair),
    installed("focus"),
    installed("discord"),
)


def build_router(settings: Settings, clock: Clock) -> Router:
    """Connect the models that are set up. To use another cloud service, change it here."""
    local = (
        OllamaProvider(settings.ollama_url, settings.ollama_model)
        if settings.ollama_model
        else None
    )
    key = None
    if settings.cloud:
        try:
            key = read_key(settings.data_dir)
        except PageError as error:
            # Everything else works without the cloud. The doctor says what is wrong.
            log_failure("cloud.key", error.code)
    fast, strong = (
        GeminiProvider(settings.gemini_url, model, key) if key else None
        for model in (settings.gemini_fast_model, settings.gemini_strong_model)
    )
    return Router(Database(settings.database_path), clock, local, fast, strong)


def check_models(settings: Settings) -> list[Check]:
    """What the doctor says about the models. It contacts Ollama, but no cloud service."""
    checks = [_check_local_model(settings)]
    if not settings.cloud:
        return [*checks, Check("cloud model", True, "switched off")]
    try:
        key = read_key(settings.data_dir)
    except PageError as error:
        return [*checks, Check("cloud model", False, error.message)]
    models = f"{settings.gemini_fast_model} and {settings.gemini_strong_model}"
    return [*checks, Check("cloud model", True, models if key else "not set up")]


def _check_local_model(settings: Settings) -> Check:
    name, model = "local model", settings.ollama_model
    if not model:
        return Check(name, True, "not set up")
    try:
        OllamaProvider(settings.ollama_url, model).require_local_model()
    except PageError as error:
        advice = {
            "model_unreachable": f" Is it running, and is {settings.ollama_url} its address?",
            "model_missing": f" Run `ollama pull {model}`, or correct PAGE_OLLAMA_MODEL.",
        }
        return Check(name, False, error.message + advice.get(error.code, ""))
    return Check(name, True, f"{model}, ready in Ollama")


def with_call(call: VoiceCall, sources: Sequence[ModuleSource] = MODULES) -> list[ModuleSource]:
    """The same modules, but the discord module can really join calls. Only the bot can do that."""

    def load() -> Register:
        # Imported here, so that a module that is off stays unloaded.
        from page.modules.discord import register

        def register_with_call(registry: Registry) -> None:
            register(registry, call)

        return register_with_call

    return [
        ModuleSource("discord", load) if source.name == "discord" else source for source in sources
    ]
