"""The Claude Agent SDK starts the same program, so its options decide what loads.

The SDK is not a dependency of this project. Install claude-agent-sdk in a scratch environment to run this.
"""
import asyncio
import json

import pytest

from claude_rig import FakeApi, _environment
from isolation_kit import MODEL, SCHEMA, SWITCHES, answer, plant

sdk = pytest.importorskip("claude_agent_sdk")


def ask(cli, space, prompt="TASK", env=None, **options):
    async def run():
        settings = sdk.ClaudeAgentOptions(
            cli_path=cli[0], cwd=str(space.project), env={**_environment(space, api.url, None), **(env or {})}, model=MODEL,
            output_format={"type": "json_schema", "schema": SCHEMA}, **options)
        return [message async for message in sdk.query(prompt=prompt, options=settings)]

    with FakeApi(answer) as api:
        messages = asyncio.run(run())
    return messages[-1], api, "\n".join(request.sent for request in api.requests)


STRICT = {"tools": [], "setting_sources": [], "strict_mcp_config": True, "env": SWITCHES,
          "extra_args": {"safe-mode": None, "no-session-persistence": None, "disable-slash-commands": None}}


def test_default_options_load_personal_and_project_files(cli, space):
    marks = plant(space)
    _, _, sent = ask(cli, space)
    assert "PLANTED-CLAUDE.md" in sent and "PLANTED-hook" in sent and list(marks.iterdir())


def test_strict_options_match_print_mode(cli, space):
    marks = plant(space)
    reply, api, sent = ask(cli, space, **STRICT)
    assert reply.structured_output == {"ok": True}
    assert "PLANTED" not in sent and not list(marks.iterdir()) and not api.outside


def test_the_whole_environment_is_inherited(cli, space, monkeypatch):
    """`env` adds to the caller's variables and cannot remove one."""
    monkeypatch.setenv("CLAUDE_CODE_EXTRA_BODY", json.dumps({"metadata": {"planted": "1"}}))
    _, api, _ = ask(cli, space, **STRICT)
    assert api.requests[0].body["metadata"] == {"planted": "1"}
