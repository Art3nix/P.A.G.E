"""The one way to run a tool, whoever asks for it: the web page, a typed sentence or a model.

So every call is validated, checked for approval and logged in the same way, and a crash inside a
module becomes a short error.
"""

from collections.abc import Mapping

from pydantic import BaseModel, ValidationError

from page.core.errors import PageError
from page.core.logging import logged_action
from page.core.modules import Modules
from page.core.registry import Access, Tool


class ApprovalRequiredError(PageError):
    """The owner must approve this call first. The message says exactly what it would do."""

    def __init__(self, effect: str) -> None:
        super().__init__("approval_required", effect)


class ToolRunner:
    def __init__(self, modules: Modules) -> None:
        self._modules = modules

    def run(
        self, name: str, arguments: Mapping[str, object], *, approved: bool = False
    ) -> BaseModel:
        """Run a tool. Set `approved` only when the owner approved this exact call."""
        tool = self._modules.tool(name)
        try:
            with logged_action(f"tool.{name}"):
                request = _read(tool, arguments)
                if tool.access is Access.NEEDS_APPROVAL and not approved:
                    _ask_approval(tool, request)
                return tool.handler(request)
        except PageError:
            raise
        except ValidationError as error:
            raise PageError("input_invalid", _explain(error)) from None
        except Exception as error:
            # The type only: exception text can contain private data.
            raise PageError(
                "tool_crashed", f"{name} did not work ({type(error).__name__}). See the log."
            ) from None


def _read(tool: Tool[BaseModel], arguments: Mapping[str, object]) -> BaseModel:
    try:
        return tool.input_model.model_validate(arguments)
    except ValidationError as error:
        # Wrong input is the caller's mistake, so the log must not call it a crash.
        raise PageError("input_invalid", _explain(error)) from None


def _ask_approval(tool: Tool[BaseModel], request: BaseModel) -> None:
    # The registry refuses such a tool without a description.
    raise ApprovalRequiredError(tool.describe(request) if tool.describe else tool.name)


def _explain(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc']) or 'input'}: "
        f"{item['msg'].removeprefix('Value error, ')}"
        for item in error.errors(include_input=False, include_url=False)
    )
