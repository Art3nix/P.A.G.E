"""Composition root: the only place that knows every module and every model."""

from page.adapters.models.ollama import OllamaProvider
from page.core.config import Settings
from page.core.modules import ModuleSource, installed
from page.core.provider import ModelProvider

# One line per module: the name of its folder in page/modules.
MODULES: tuple[ModuleSource, ...] = (installed("focus"), installed("projects"))


def build_provider(settings: Settings) -> ModelProvider | None:
    """The model that answers what the instant route cannot, or None if none is set up."""
    if settings.ollama_model:
        return OllamaProvider(settings.ollama_url, settings.ollama_model)
    return None
