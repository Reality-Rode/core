"""MCP server exposing retrieve, search, metadata tools (mcp 2.4 signatures)."""
from datetime import date
from pathlib import Path
import json
import os
import re
import subprocess
import sys
from typing import Any

from mcp.server.lowlevel.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    Tool, TextContent, ListToolsResult, CallToolResult,
    CallToolRequestParams,
)

import yaml

from .schema import validate_frontmatter
from .store import KnowledgeStore


def _get_store() -> KnowledgeStore:
    here = Path(__file__).resolve()
    for parent in [here] + list(here.parents):
        cand = parent / "knowledge"
        if cand.is_dir() and (cand / "policy-auth.md").exists():
            return KnowledgeStore(cand)
    raise RuntimeError("Knowledge corpus not found (expected repo-level knowledge/ with policy-auth.md)")


def _proposals_dir() -> Path:
    store = _get_store()
    proposals = store.knowledge_dir / "proposals"
    proposals.mkdir(parents=True, exist_ok=True)
    return proposals


def _slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9\s-]", "", title.lower())
    s = re.sub(r"[\s-]+", "-", s).strip("-")
    return (s[:64].strip("-")) or "untitled"


def _write_proposal(title: str, body: str, model: str | None = None, task_id: str | None = None, dest: Path | None = None) -> tuple[str, str]:
    if dest is None:
        dest = _proposals_dir()
    slug = _slugify(title)
    today = date.today().strftime("%Y%m%d")
    pid = f"proposal-{slug}-{today}"
    model_str = model or "unknown"
    tags = ["auto-generated", "opencode"]
    if task_id:
        tags.append(f"task:{task_id}")
    frontmatter: dict[str, Any] = {
        "id": pid,
        "type": "procedure",
        "source": f"opencode/{model_str}",
        "owner": "opencode",
        "confidence": 0.4,
        "effective_from": date.today().isoformat(),
        "tags": tags,
    }
    validate_frontmatter(frontmatter)
    fm = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True)
    content = f"---\n{fm}---\n\n{body}\n"
    path = dest / f"{pid}.md"
    path.write_text(content, encoding="utf-8")
    return str(path), pid


async def on_list_tools(ctx: Any, params: Any) -> ListToolsResult:
    tools = [
        Tool(name="retrieve", description="Retrieve a knowledge doc by id", inputSchema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}),
        Tool(name="search", description="Search knowledge by query or tags", inputSchema={"type": "object", "properties": {"query": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}}}}),
        Tool(name="metadata", description="Get versioning metadata for a doc", inputSchema={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}),
        Tool(name="propose", description="Propose a new procedure", inputSchema={"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}, "model": {"type": "string"}, "task_id": {"type": "string"}}, "required": ["title", "body"]}),
        Tool(name="status", description="Get system status and proposals", inputSchema={"type": "object", "properties": {}}),
        Tool(name="refresh", description="Refresh dashboard metrics", inputSchema={"type": "object", "properties": {}}),
    ]
    return ListToolsResult(tools=tools)


async def on_call_tool(ctx: Any, params: CallToolRequestParams) -> CallToolResult:
    store = _get_store()
    name = params.name
    arguments = params.arguments or {}
    if name == "retrieve":
        doc = store.get(arguments.get("id", ""))
        text = str(doc.model_dump() if doc else "Not found")
        return CallToolResult(content=[TextContent(type="text", text=text)])
    elif name == "search":
        results = store.search(arguments.get("query"), arguments.get("tags"))
        return CallToolResult(content=[TextContent(type="text", text=str([d.id for d in results]))])
    elif name == "metadata":
        history = store.get_version_history(arguments.get("id", ""))
        return CallToolResult(content=[TextContent(type="text", text=str(history))])
    elif name == "propose":
        path, pid = _write_proposal(
            arguments.get("title", ""),
            arguments.get("body", ""),
            arguments.get("model"),
            arguments.get("task_id"),
        )
        return CallToolResult(content=[TextContent(type="text", text=f"{path}\n{pid}")])
    elif name == "status":
        repo_root = store.knowledge_dir.parent
        metrics = repo_root / "dashboard" / "public" / "data" / "metrics.json"
        proposals_dir = store.knowledge_dir / "proposals"
        props = [p.stem for p in proposals_dir.glob("*.md")] if proposals_dir.exists() else []
        if metrics.exists():
            try:
                data = json.loads(metrics.read_text(encoding="utf-8"))
            except Exception:
                data = {}
            vsr = data.get("verified_task_success_rate", {}).get("value", "n/a")
            sfr = data.get("silent_failure_rate", {}).get("value", "n/a")
            rcr = data.get("retrospective_catch_rate", {}).get("value", "n/a")
            text = f"verified_task_success_rate={vsr} silent_failure_rate={sfr} retrospective_catch_rate={rcr} proposals={props}"
        else:
            text = f"metrics.json missing proposals={props}"
        return CallToolResult(content=[TextContent(type="text", text=text)])
    elif name == "refresh":
        repo_root = store.knowledge_dir.parent
        env = os.environ.copy()
        paths = [
            str(repo_root / "packages" / "pipeline" / "src"),
            str(repo_root / "packages" / "knowledge" / "src"),
            str(repo_root / "packages" / "harness" / "src"),
            str(repo_root / "packages" / "metrics" / "src"),
            str(repo_root / "packages" / "closedloop" / "src"),
            str(repo_root / "packages" / "runtime" / "src"),
        ]
        env["PYTHONPATH"] = os.pathsep.join(paths)
        cmd = [sys.executable, "-m", "pipeline.export_ui"]
        try:
            proc = subprocess.run(cmd, cwd=repo_root, env=env, capture_output=True, text=True, timeout=60)
            out = proc.stdout + proc.stderr
            metrics = repo_root / "dashboard" / "public" / "data" / "metrics.json"
            exists = metrics.exists()
            return CallToolResult(content=[TextContent(type="text", text=f"stdout/stderr:\n{out}\nmetrics exists: {exists}")])
        except Exception as e:
            return CallToolResult(content=[TextContent(type="text", text=f"error: {e}")])
    return CallToolResult(content=[])


server = Server(
    "realityrode-knowledge",
    on_list_tools=on_list_tools,
    on_call_tool=on_call_tool,
)


async def main():
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
