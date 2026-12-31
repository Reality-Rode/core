"""In-process MCP handler tests (mcp 2.4 signatures)."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from knowledge import mcp_server
from knowledge.mcp_server import on_list_tools, on_call_tool


@pytest.mark.asyncio
async def test_guide_tool_requires_a_team_and_assignment(monkeypatch):
    from pipeline import team_directories
    monkeypatch.setattr(team_directories, "match_team", lambda *a: None)
    params = SimpleNamespace(name="guide", arguments={"session": "job", "assignment": "stale", "action": "list"})
    result = await on_call_tool(_dummy_ctx(), params)
    assert result.is_error
    assert "refused" in result.content[0].text


def _dummy_ctx():
    return SimpleNamespace()


@pytest.mark.asyncio
async def test_list_tools_handler():
    result = await on_list_tools(_dummy_ctx(), None)
    names = [t.name for t in result.tools]
    assert "guide" in names
    assert "retrieve" in names and "search" in names and "metadata" in names and "propose" in names and "status" in names and "refresh" in names


@pytest.mark.asyncio
async def test_bug_report_tool_is_listed_only_when_drafts_are_on(monkeypatch):
    from pipeline import bug_report_draft

    async def names():
        return [tool.name for tool in (await on_list_tools(_dummy_ctx(), None)).tools]

    monkeypatch.delenv(bug_report_draft.FLAG, raising=False)
    assert "propose_bug_report" not in await names()
    params = SimpleNamespace(name="propose_bug_report", arguments={"task": "run-1"})
    assert (await on_call_tool(_dummy_ctx(), params)).is_error

    monkeypatch.setenv(bug_report_draft.FLAG, "1")
    assert "propose_bug_report" in await names()
    calls = []
    monkeypatch.setattr(bug_report_draft, "propose", lambda *args: calls.append(args) or {"saved": True, "message": "Noted"})
    assert not (await on_call_tool(_dummy_ctx(), params)).is_error
    assert calls == [("default", {"task": "run-1"})]


@pytest.mark.asyncio
async def test_retrieve_handler():
    params = SimpleNamespace(name="retrieve", arguments={"id": "policy-auth"})
    result = await on_call_tool(_dummy_ctx(), params)
    assert "policy-auth" in str(result.content[0].text)


@pytest.mark.asyncio
async def test_search_handler():
    params = SimpleNamespace(name="search", arguments={"tags": ["security"]})
    result = await on_call_tool(_dummy_ctx(), params)
    assert "policy-auth" in str(result.content[0].text)


@pytest.mark.asyncio
async def test_propose_and_status(tmp_path):
    from knowledge.mcp_server import _write_proposal
    p, pid = _write_proposal("Test Title!", "body here", task_id="T-123", dest=tmp_path)
    assert "title: Test Title!" in Path(p).read_text(encoding="utf-8")
    assert pid.startswith("proposal-test-title-")
    assert (tmp_path / f"{pid}.md").exists()
    params = SimpleNamespace(name="status", arguments={})
    result = await on_call_tool(_dummy_ctx(), params)
    assert isinstance(json.loads(result.content[0].text)["proposals"], list)


def _client(name):
    return SimpleNamespace(session=SimpleNamespace(client_params=SimpleNamespace(client_info=SimpleNamespace(name=name))))


@pytest.mark.parametrize(("host", "provider", "client", "owner", "source"), [
    ("claude-code", "anthropic", "claude-code", "claude-code", "claude-code/anthropic/m"),
    ("claude-code", None, "opencode", "claude-code", "claude-code/m"),
    (None, None, "opencode", "opencode", "opencode/m"),
    (None, None, "codex-mcp-client", "unknown", "unknown/m"),
    (None, None, None, "unknown", "unknown/m"),
])
@pytest.mark.asyncio
async def test_proposal_names_its_host(tmp_path, monkeypatch, host, provider, client, owner, source):
    monkeypatch.setattr(mcp_server, "_HOST", host)
    monkeypatch.setattr(mcp_server, "_PROVIDER", provider)
    monkeypatch.setattr(mcp_server, "_proposals_dir", lambda: tmp_path)
    params = SimpleNamespace(name="propose", arguments={"title": "Lesson", "body": "Text", "model": "m"})
    reply = json.loads((await on_call_tool(_client(client), params)).content[0].text)
    meta = yaml.safe_load(Path(reply["path"]).read_text(encoding="utf-8").split("---\n")[1])
    assert reply["id"] == meta["id"]
    assert (meta["owner"], meta["source"], meta["tags"]) == (owner, source, ["auto-generated", owner])


@pytest.mark.parametrize("value", ["", "two words", "a/b", "x\nowner: y", "a" * 65])
def test_host_label_rejects_unsafe_text(value):
    with pytest.raises(ValueError):
        mcp_server._label(value)
    assert mcp_server._label(" Claude-Code ") == "claude-code"


@pytest.mark.parametrize(("name", "arguments"), [
    ("retrieve", {"id": "policy-auth"}), ("retrieve", {"id": "missing"}),
    ("search", {"query": "auth"}), ("search", {"query": "zzzzqq"}),
    ("metadata", {"id": "policy-auth"}), ("metadata", {"id": "missing"}),
    ("status", {}), ("guide", {"session": "job", "assignment": "stale", "action": "list"}),
])
@pytest.mark.asyncio
async def test_tool_results_are_json(name, arguments):
    result = await on_call_tool(_dummy_ctx(), SimpleNamespace(name=name, arguments=arguments))
    json.loads(result.content[0].text)


@pytest.mark.parametrize("fails", [False, True])
@pytest.mark.asyncio
async def test_refresh_reports_json(monkeypatch, fails):
    def run(*args, **kwargs):
        if fails:
            raise OSError("no interpreter")
        return SimpleNamespace(returncode=0, stdout="exported", stderr="")
    monkeypatch.setattr(mcp_server.subprocess, "run", run)
    result = await on_call_tool(_dummy_ctx(), SimpleNamespace(name="refresh", arguments={}))
    assert json.loads(result.content[0].text)["ok"] is not fails


@pytest.mark.parametrize(("flags", "client", "owner"), [
    (["--host", "claude-code", "--provider", "anthropic"], "claude-code", "claude-code"),
    ([], "opencode", "opencode"),
    ([], "another-client", "unknown"),
])
@pytest.mark.asyncio
async def test_server_process_labels_and_describes_tools(tmp_path, flags, client, owner):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import Implementation

    root = Path(__file__).resolve().parents[3]
    # A disposable checkout keeps the test proposal out of the real knowledge folder.
    (tmp_path / "packages/pipeline/src/pipeline").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("")
    (tmp_path / "knowledge").mkdir()
    sources = [str(root / "packages" / name / "src") for name in ("knowledge", "pipeline")]
    server = StdioServerParameters(
        command=sys.executable, cwd=str(tmp_path),
        args=["-B", "-m", "knowledge.mcp_server", "--org", "default", "--repo", str(tmp_path), *flags],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sources)},
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write, client_info=Implementation(name=client, version="1")) as session:
            started = await session.initialize()
            assert "Search before" in started.instructions and "Propose" in started.instructions
            hints = {tool.name: tool.annotations.read_only_hint for tool in (await session.list_tools()).tools}
            assert hints == {"guide": False, "retrieve": True, "search": True, "metadata": True,
                             "propose": False, "status": True, "refresh": False}
            reply = await session.call_tool("propose", {"title": "Lesson", "body": "Text"})
    path = Path(json.loads(reply.content[0].text)["path"])
    assert path.is_relative_to(tmp_path)
    assert yaml.safe_load(path.read_text(encoding="utf-8").split("---\n")[1])["owner"] == owner
