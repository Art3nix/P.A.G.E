"""All modules of P.A.G.E together, where one uses what others offer."""

from pathlib import Path

from fakes import FakeClock

from page.app import MODULES
from page.core.config import Settings
from page.core.instant import InstantRoute
from page.core.modules import Modules
from page.core.runner import ToolRunner


def test_every_step_of_the_first_protocols_is_understood(tmp_path: Path, clock: FakeClock) -> None:
    modules = Modules(Settings(data_dir=tmp_path), clock, MODULES)
    modules.migrate()
    runner = ToolRunner(modules)
    route = InstantRoute(modules, runner)
    found = runner.run("protocols_list", {})
    for protocol in found.model_dump()["protocols"]:
        assert route.tool_for(protocol["name"]) == "protocols_run"
        for step in protocol["steps"]:
            assert route.tool_for(step) not in {None, "protocols_run"}, step
