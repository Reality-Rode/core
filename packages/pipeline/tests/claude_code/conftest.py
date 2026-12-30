import os
from pathlib import Path

import pytest

from claude_rig import Workspace, find_cli


@pytest.fixture(scope="session")
def cli() -> list[str]:
    """The pinned CLI. Tests skip without it, unless CI sets RR_REQUIRE_CLAUDE_CLI."""
    command, detail = find_cli()
    if command is None:
        if os.environ.get("RR_REQUIRE_CLAUDE_CLI") == "1":
            pytest.fail(detail)
        pytest.skip(detail)
    return command


@pytest.fixture
def space(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path / "rig")
