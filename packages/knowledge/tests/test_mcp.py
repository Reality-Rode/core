"""In-process MCP handler tests (mcp 2.4 signatures)."""
import asyncio
from types import SimpleNamespace

import pytest

from knowledge.mcp_server import on_list_tools, on_call_tool


def _dummy_ctx():
    return SimpleNamespace()


@pytest.mark.asyncio
async def test_list_tools_handler():
    result = await on_list_tools(_dummy_ctx(), None)
    names = [t.name for t in result.tools]
    assert "retrieve" in names and "search" in names and "metadata" in names and "propose" in names and "status" in names and "refresh" in names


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
    assert pid.startswith("proposal-test-title-")
    assert (tmp_path / f"{pid}.md").exists()
    params = SimpleNamespace(name="status", arguments={})
    result = await on_call_tool(_dummy_ctx(), params)
    assert "proposals=" in str(result.content[0].text)
