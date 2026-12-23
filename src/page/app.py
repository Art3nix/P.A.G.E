"""Composition root: the only place that knows every module and every model."""

from page.adapters.models.ollama import OllamaProvider
from page.core.config import Settings
from page.core.modules import ModuleSource, installed
from page.core.provider import ModelProvider
from page.core.registry import Register, Registry


def _load_calendar() -> Register:
    """The calendar module, reading iCloud. Imported here, so a problem stays in the module."""
    from page.adapters.calendars.icloud import ICloudCalendar
    from page.modules.calendar import register

    def register_with_icloud(registry: Registry) -> None:
        register(registry, ICloudCalendar(registry.context.settings.data_dir))

    return register_with_icloud


# One line per module: the name of its folder in page/modules.
MODULES: tuple[ModuleSource, ...] = (
    installed("focus"),
    ModuleSource("calendar", _load_calendar),
)


def build_provider(settings: Settings) -> ModelProvider | None:
    """The model that answers what the instant route cannot, or None if none is set up."""
    if settings.ollama_model:
        return OllamaProvider(settings.ollama_url, settings.ollama_model)
    return None
