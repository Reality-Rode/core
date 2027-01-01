"""Page notes: create/accept proposals via knowledge and closedloop."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

import knowledge.mcp_server as mcp

from .injector import split_frontmatter


ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def create_note(title: str, body: str, proposals_dir: Path) -> tuple[str, str]:
    if not title or not body:
        raise ValueError("empty title or body")
    from datetime import date
    target = proposals_dir / f"proposal-{mcp._slugify(title)}-{date.today():%Y%m%d}.md"
    if target.is_symlink():
        raise ValueError("proposal cannot be a symbolic link")
    return mcp._write_proposal(title, body, dest=proposals_dir)


def accept_note(note_id: str, proposals_dir: Path, knowledge_dir: Path) -> Path:
    if not ID_RE.match(note_id):
        raise ValueError("bad id")
    path = proposals_dir / f"{note_id}.md"
    if path.is_symlink() or not path.resolve().is_relative_to(proposals_dir.resolve()):
        raise ValueError("proposal escapes its directory")
    if not path.exists():
        raise FileNotFoundError(str(path))
    import yaml
    content = path.read_text(encoding="utf-8")
    sections = split_frontmatter(content)
    meta = yaml.safe_load(sections[0]) if sections else None
    if not isinstance(meta, dict) or meta.get("id") != note_id:
        raise ValueError("proposal id mismatch")
    target = knowledge_dir / f"{note_id}.md"
    if target.is_symlink() or not target.resolve().is_relative_to(knowledge_dir.resolve()):
        raise ValueError("target escapes knowledge directory")
    knowledge_dir.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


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
        if cand.is_dir() and (parent / "pyproject.toml").is_file() and (parent / "packages" / "pipeline" / "src" / "pipeline").is_dir():
            return parent
    raise RuntimeError("repo root not found")


def _default_refresh(repo: Path, org_id: str = "default") -> None:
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
        [sys.executable, "-m", "pipeline.export_ui", "--repo", str(repo), "--org", org_id],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=None)
    parser.add_argument("--org", default=None)
    args = parser.parse_args(argv)
    try:
        from .org_context import resolve_org
        from .org_resolver import select_org
        repo = args.repo or _find_repo_root()
        org = resolve_org(repo, select_org(args.org, pointer=Path.home() / ".reality-rode" / "active-org"))
        data = json.load(sys.stdin)
        proposals_dir = org.knowledge_dir / "proposals"
        if not proposals_dir.resolve().is_relative_to(org.knowledge_dir):
            raise ValueError("proposals directory escapes knowledge directory")
        proposals_dir.mkdir(parents=True, exist_ok=True)
        result = handle(data, proposals_dir=proposals_dir, knowledge_dir=org.knowledge_dir,
                        refresh=lambda: _default_refresh(org.code_root, org.org_id))
    except (ValueError, OSError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
