"""Closed loop: ProductionFailure -> knowledge proposal + eval case -> metric improvement."""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime, date
from pathlib import Path
from typing import Any


@dataclass
class ProductionFailure:
    task_id: str
    agent_id: str
    error: str
    timestamp: str


def propose_knowledge_update(failure: ProductionFailure) -> str:
    """Return markdown with YAML frontmatter for KnowledgeDoc."""
    doc_id = f"fix-{failure.task_id}-{datetime.now().strftime('%Y%m%d')}"
    tags_list = ["auto-generated", failure.task_id]
    frontmatter = {
        "id": doc_id,
        "type": "procedure",
        "source": f"production-failure:{failure.task_id}",
        "owner": "closedloop",
        "confidence": 0.8,
        "effective_from": date.today().isoformat(),
        "tags": tags_list,
    }
    tags_yaml = "\n".join(f"- {t}" for t in tags_list)
    body = f"""---
id: {frontmatter['id']}
type: {frontmatter['type']}
source: {frontmatter['source']}
owner: {frontmatter['owner']}
confidence: {frontmatter['confidence']}
effective_from: {frontmatter['effective_from']}
tags:
{tags_yaml}
---

# Auto-proposed fix for {failure.task_id}

Production failure: {failure.error}
Agent: {failure.agent_id}
Timestamp: {failure.timestamp}

Add handling / knowledge for this case.
"""
    return body


def propose_eval_case(failure: ProductionFailure) -> dict[str, Any]:
    """Return EvalRun-compatible dict (failed case for the task)."""
    return {
        "task_id": failure.task_id,
        "agent_id": failure.agent_id,
        "passed": False,
        "score": 0.2,
        "faults": ["production-failure"],
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }


def load_fixtures(base: Path) -> tuple[list[dict], list[dict]]:
    """Load minimal prod + eval fixtures (copies or references)."""
    prod_path = base / "prod.json"
    eval_path = base / "eval.jsonl"
    prods = json.loads(prod_path.read_text()) if prod_path.exists() else []
    evals = []
    if eval_path.exists():
        for line in eval_path.read_text().splitlines():
            if line.strip():
                evals.append(json.loads(line))
    return prods, evals


def write_proposal(failure: ProductionFailure, dest_dir: Path | None = None) -> Path:
    """Write markdown proposal under dest_dir (defaults to repo knowledge/proposals)."""
    if dest_dir is None:
        # relative to this file's repo: assume core/ is repo root
        dest_dir = Path(__file__).resolve().parents[4] / "knowledge" / "proposals"
    dest_dir.mkdir(parents=True, exist_ok=True)
    md = propose_knowledge_update(failure)
    doc_id = md.split("id: ")[1].split("\n")[0].strip()
    out = dest_dir / f"{doc_id}.md"
    out.write_text(md, encoding="utf-8")
    return out


def append_eval_case(failure: ProductionFailure, jsonl_path: Path) -> None:
    """Append propose_eval_case as one JSON line to jsonl_path."""
    case = propose_eval_case(failure)
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(case) + "\n")


def promote_proposal(proposal_path: Path, knowledge_dir: Path) -> Path:
    """Promote a proposal markdown (with frontmatter) into knowledge_dir as {doc_id}.md.
    Does not delete source. Raises if no id in frontmatter.
    """
    content = proposal_path.read_text(encoding="utf-8")
    if "id: " not in content:
        raise ValueError("no id")
    doc_id = content.split("id: ")[1].split("\n")[0].strip()
    if not doc_id:
        raise ValueError("no id")
    knowledge_dir.mkdir(parents=True, exist_ok=True)
    dest = knowledge_dir / f"{doc_id}.md"
    dest.write_text(content, encoding="utf-8")
    return dest


def write_pr_note(proposal_path: Path, dest: Path) -> Path:
    """Write a markdown file describing a GitHub PR (title, body quoting the proposal).
    Does NOT call gh CLI or network.
    """
    content = proposal_path.read_text(encoding="utf-8")
    title = f"Auto knowledge update: {proposal_path.stem}"
    body = f"""## Summary
This PR proposes a knowledge update derived from production failure analysis.

## Proposal Content
```
{content[:2000]}
```

## Next Steps
- Review the attached proposal.
- Promote if validated.
"""
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"pr-note-{proposal_path.stem}.md"
    out.write_text(f"# {title}\n\n{body}", encoding="utf-8")
    return out
