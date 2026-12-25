"""Page notes: create/accept proposals via knowledge and closedloop."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

import knowledge.mcp_server as mcp
from closedloop.closedloop import promote_proposal


ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def create_note(title: str, body: str, proposals_dir: Path) -> tuple[str, str]:
    if not title or not body:
        raise ValueError("empty title or body")
    return mcp._write_proposal(title, body, dest=proposals_dir)


def accept_note(note_id: str, proposals_dir: Path, knowledge_dir: Path) -> Path:
    if not ID_RE.match(note_id):
        raise ValueError("bad id")
    path = proposals_dir / f"{note_id}.md"
    if not path.exists():
        raise FileNotFoundError(str(path))
    return promote_proposal(path, knowledge_dir)


def handle(
    payload: dict[str, Any],
    *,
    proposals_dir: Path,
    knowledge_dir: Path,
    refresh: Callable[[], None],
) -> dict[str, Any]:
    action = payload.get("action")
    if action == "create":
        title = payload.get("title", "")
        body = payload.get("body", "")
        try:
            path, pid = create_note(title, body, proposals_dir)
            refresh()
            return {"ok": True, "id": pid, "path": path}
        except Exception as e:
            return {"ok": False, "error": str(e)}
    elif action == "accept":
        note_id = payload.get("id", "")
        try:
            dest = accept_note(note_id, proposals_dir, knowledge_dir)
            refresh()
            return {"ok": True, "id": note_id, "path": str(dest)}
        except Exception as e:
            return {"ok": False, "error": str(e)}
    else:
        return {"ok": False, "error": "unknown action"}


def _find_repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in [here] + list(here.parents):
        cand = parent / "knowledge"
        if cand.is_dir() and (cand / "policy-auth.md").exists():
            return parent
    raise RuntimeError("repo root not found")


def _default_refresh(repo: Path) -> None:
    pkg_srcs = [
        repo / "packages" / "pipeline" / "src",
        repo / "packages" / "knowledge" / "src",
        repo / "packages" / "closedloop" / "src",
        repo / "packages" / "metrics" / "src",
        repo / "packages" / "harness" / "src",
        repo / "packages" / "runtime" / "src",
    ]
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(str(p) for p in pkg_srcs)
    subprocess.run(
        [sys.executable, "-m", "pipeline.export_ui"],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )


if __name__ == "__main__":
    import os
    data = json.load(sys.stdin)
    repo = _find_repo_root()
    proposals_dir = repo / "knowledge" / "proposals"
    proposals_dir.mkdir(parents=True, exist_ok=True)
    knowledge_dir = repo / "knowledge"
    def refresh():
        _default_refresh(repo)
    result = handle(data, proposals_dir=proposals_dir, knowledge_dir=knowledge_dir, refresh=refresh)
    print(json.dumps(result))
    sys.exit(0 if result.get("ok") else 1)
