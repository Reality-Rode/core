"""Real stdio MCP consult + fallback to in-process and knowledge."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _find_repo_root() -> Path | None:
    here = Path(__file__).resolve()
    for parent in [here, *here.parents]:
        if (parent / "pyproject.toml").is_file() and (parent / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return parent
    return None


async def consult_stdio(query: str) -> str:
    repo = _find_repo_root()
    if repo is None:
        raise RuntimeError("repo root not found")

    knowledge_src = repo / "packages" / "knowledge" / "src"
    if not knowledge_src.exists():
        raise RuntimeError("knowledge src not found")

    env = os.environ.copy()
    # The knowledge server resolves organization scope through this checkout's pipeline.
    env["PYTHONPATH"] = os.pathsep.join((str(knowledge_src), str(repo / "packages" / "pipeline" / "src")))

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "knowledge.mcp_server"],
        env=env,
        cwd=str(repo),
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            search_res = await session.call_tool("search", {"query": query})
            text = ""
            if search_res.content:
                text = str(search_res.content[0].text) if hasattr(search_res.content[0], "text") else str(search_res.content[0])
            for doc_id in ("policy-auth", "fact-rate-limit"):
                if doc_id in text:
                    retrieve_res = await session.call_tool("retrieve", {"id": doc_id})
                    if retrieve_res.content:
                        return str(retrieve_res.content[0].text) if hasattr(retrieve_res.content[0], "text") else str(retrieve_res.content[0])
            return text


def consult_mcp(query: str) -> str:
    from .knowledge_tools import consult_knowledge

    # try stdio
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop is None:
        try:
            return asyncio.run(consult_stdio(query))
        except Exception:
            pass  # fall to in-process

    # in-process path
    try:
        from types import SimpleNamespace
        from knowledge.mcp_server import on_call_tool

        async def _call(name: str, arguments: dict[str, Any]) -> str:
            result = await on_call_tool(None, SimpleNamespace(name=name, arguments=arguments))
            content = getattr(result, "content", None) or []
            if not content:
                return ""
            return str(getattr(content[0], "text", content[0]))

        ids = asyncio.run(_call("search", {"query": query}))
        if "policy-auth" in ids or "fact-rate-limit" in ids:
            for doc_id in ("policy-auth", "fact-rate-limit"):
                if doc_id in ids:
                    try:
                        return asyncio.run(_call("retrieve", {"id": doc_id}))
                    except Exception:
                        break
        if ids and ids not in ("[]", "Not found"):
            return ids
    except Exception:
        pass

    return consult_knowledge(query)
