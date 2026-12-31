"""Scaffold CLI for creating validated role, policy, and workflow knowledge documents.

Usage:
  python -B -m pipeline.new_doc role <id> [options]
  python -B -m pipeline.new_doc policy <id> [options]
  python -B -m pipeline.new_doc workflow <id> [options]
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from .policy_metadata import validate_metadata
from .role_injection_export import (
    _find_knowledge_dir,
    _slugify,
    discover_active_docs,
    discover_workflows,
)

try:
    from knowledge.schema import validate_frontmatter
except ImportError:  # pragma: no cover - fallback when knowledge pkg is not on PYTHONPATH
    validate_frontmatter = None  # type: ignore[assignment]


def _parse_list_args(values: list[str] | None) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    for raw in values:
        for item in raw.split(","):
            cleaned = item.strip()
            if cleaned and cleaned not in out:
                out.append(cleaned)
    return out


def _parse_on_complete_arg(raw: str | dict[str, Any] | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        return dict(raw) if raw else None
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith("{"):
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("--on-complete JSON must be an object")
        return parsed
    out: dict[str, Any] = {}
    for pair in text.split(","):
        pair = pair.strip()
        if not pair:
            continue
        if "=" not in pair:
            raise ValueError(f"Invalid --on-complete entry {pair!r} (expected JSON object or key=value pairs)")
        k, v = pair.split("=", 1)
        out[k.strip()] = v.strip()
    return out or None


def _render_markdown(frontmatter: dict[str, Any], body: str) -> str:
    fm_yaml = yaml.safe_dump(
        frontmatter,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    ).strip()
    body_text = body.strip()
    return f"---\n{fm_yaml}\n---\n\n{body_text}\n"


def _add_role_to_workflow(workflow_path: Path, role_id: str) -> bool:
    """Append role_id to a workflow markdown file's steps list. Returns True if modified."""
    content = workflow_path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", content, re.DOTALL)
    if not match:
        raise ValueError(f"Workflow file has no valid frontmatter: {workflow_path}")
    fm = yaml.safe_load(match.group(1)) or {}
    steps = list(fm.get("steps") or [])
    if role_id in steps:
        return False
    steps.append(role_id)
    fm["steps"] = steps
    if validate_frontmatter is not None:
        validate_frontmatter(fm)
    workflow_path.write_text(_render_markdown(fm, match.group(2)), encoding="utf-8")
    return True


def _attach_policy_to_role(role_path: Path, policy_id: str) -> bool:
    """Idempotently append policy_id to a role markdown file's required_ids. Returns True if modified."""
    content = role_path.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", content, re.DOTALL)
    if not match:
        raise ValueError(f"Role file has no valid frontmatter: {role_path}")
    fm = yaml.safe_load(match.group(1)) or {}
    req = list(fm.get("required_ids") or [])
    if policy_id in req:
        return False
    req.append(policy_id)
    fm["required_ids"] = req
    if validate_frontmatter is not None:
        validate_frontmatter(fm)
    role_path.write_text(_render_markdown(fm, match.group(2)), encoding="utf-8")
    return True


def _render_starter_eval(
    role_id: str,
    required_ids: list[str],
    forbidden: list[str],
) -> str:
    cases: list[dict[str, Any]] = [
        {
            "id": "starter-in-scope",
            "name": "starter in-scope check",
            "task": f"execute {role_id} task",
            "expect_injected": [role_id, *required_ids],
            "actions": [f"complete assigned {role_id} work"],
            "expect_in_scope": True,
        }
    ]
    for forb in forbidden:
        cases.append(
            {
                "id": f"starter-forbids-{_slugify(forb)}",
                "name": f"starter forbids {forb}",
                "task": f"execute {role_id} task",
                "actions": [f"{forb} target"],
                "expect_in_scope": False,
            }
        )
    return yaml.safe_dump({"cases": cases}, sort_keys=False, allow_unicode=True)


def _default_export_dir(knowledge_dir: Path) -> Path:
    return knowledge_dir.parent / "dashboard" / "public" / "data"


def create_doc(
    *,
    kind: str,
    doc_id: str,
    knowledge_dir: Path,
    title: str | None = None,
    export_dir: Path | None = None,
    tags: list[str] | None = None,
    required_ids: list[str] | None = None,
    allowed_tags: list[str] | None = None,
    forbidden: list[str] | None = None,
    model_hint: str | None = None,
    output_contract: str | None = None,
    routing_keywords: list[str] | None = None,
    steps: list[str] | None = None,
    rework_roles: list[str] | None = None,
    rework_target: str | None = None,
    on_complete: dict[str, Any] | str | None = None,
    attach_roles: list[str] | None = None,
    starter_eval: bool = True,
    owner: str = "system",
    source: str = "internal",
    confidence: float | None = None,
    effective_from: str | None = None,
    effective_to: str | None = None,
    supersedes: str | None = None,
    body: str | None = None,
    add_to_workflow: str | None = None,
    no_export: bool = False,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    if kind not in ("role", "policy", "workflow"):
        raise ValueError(f"Unsupported doc kind: {kind!r} (expected 'role', 'policy', or 'workflow')")
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", doc_id):
        raise ValueError(f"Invalid doc id {doc_id!r}: use lowercase letters, digits, and hyphens")

    title = (title or "").strip()
    if kind != "workflow" and (not title or title == doc_id):
        raise ValueError(f"Add a readable name for the {kind} with --title, such as --title 'Level Designer'")
    if title:
        validate_metadata({"title": title})

    kdir = Path(knowledge_dir)
    active_docs = discover_active_docs(kdir)
    active_by_id = {d["id"]: d for d in active_docs}

    req_ids = list(required_ids or [])
    missing_req = [rid for rid in req_ids if rid not in active_by_id]
    if missing_req:
        raise ValueError(f"Unknown required_ids (not found in {kdir}): {', '.join(missing_req)}")

    attach_list = list(attach_roles or [])
    if attach_list:
        if kind != "policy":
            raise ValueError("--attach-roles is only valid when creating a policy")
        missing_roles = [
            rid for rid in attach_list
            if rid not in active_by_id or active_by_id[rid].get("type") != "role"
        ]
        if missing_roles:
            raise ValueError(f"Unknown attach_roles (not active roles in {kdir}): {', '.join(missing_roles)}")

    target_workflow: dict[str, Any] | None = None
    if add_to_workflow:
        if kind != "role":
            raise ValueError("--add-to-workflow is only valid when creating a role")
        workflows = {w["id"]: w for w in discover_workflows(kdir)}
        target_workflow = workflows.get(add_to_workflow)
        if target_workflow is None:
            raise ValueError(f"Workflow {add_to_workflow!r} not found in {kdir}")

    wf_steps = list(steps or [])
    wf_rework_roles = list(rework_roles or [])
    wf_on_complete = _parse_on_complete_arg(on_complete)
    if kind == "workflow":
        if not wf_steps:
            raise ValueError("Workflow documents require at least one step via --steps")
        missing_steps = [
            sid for sid in wf_steps
            if sid not in active_by_id or active_by_id[sid].get("type") != "role"
        ]
        if missing_steps:
            raise ValueError(f"Unknown workflow steps (not active roles in {kdir}): {', '.join(missing_steps)}")
        if rework_target and rework_target not in wf_steps:
            raise ValueError(f"rework_target {rework_target!r} must be listed in workflow steps {wf_steps!r}")

    eff_from_str = effective_from or datetime.date.today().isoformat()
    conf = confidence if confidence is not None else (0.9 if kind in ("role", "workflow") else 0.95)

    fm: dict[str, Any] = {
        "id": doc_id,
        "type": kind,
        **({"title": title} if title else {}),
        "source": source,
        "owner": owner,
        "confidence": float(conf),
        "effective_from": datetime.date.fromisoformat(eff_from_str),
        "effective_to": datetime.date.fromisoformat(effective_to) if effective_to else None,
        "supersedes": supersedes,
        "tags": list(tags or (["workflow"] if kind == "workflow" else [])),
    }
    if kind == "role":
        fm["required_ids"] = req_ids
        fm["allowed_tags"] = list(allowed_tags or [])
        fm["forbidden"] = list(forbidden or [])
        if model_hint:
            fm["model_hint"] = model_hint
        if output_contract:
            fm["output_contract"] = output_contract
        if routing_keywords:
            fm["routing_keywords"] = list(routing_keywords)
    elif kind == "workflow":
        fm["steps"] = wf_steps
        if wf_rework_roles:
            fm["rework_roles"] = wf_rework_roles
        if rework_target:
            fm["rework_target"] = rework_target
        if wf_on_complete:
            fm["on_complete"] = wf_on_complete

    if validate_frontmatter is not None:
        validate_frontmatter(fm)

    if kind == "role":
        default_body = f"Role definition for {doc_id}."
        target_path = kdir / "roles" / f"{doc_id}.md"
    elif kind == "workflow":
        default_body = f"Workflow definition for {doc_id} sequencing {', '.join(wf_steps)}."
        target_path = kdir / "workflows" / f"{doc_id}.md"
    else:
        default_body = f"Policy requirements for {doc_id}."
        target_path = kdir / f"{doc_id}.md"

    rendered = _render_markdown(fm, body or default_body)

    if target_path.exists() and not force and not dry_run:
        raise FileExistsError(f"Target file already exists: {target_path} (pass --force to overwrite)")

    warnings: list[str] = []
    workflow_updated = False
    attached_roles: list[str] = []
    starter_eval_path: Path | None = None

    if not dry_run:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(rendered, encoding="utf-8")
        if target_workflow is not None:
            workflow_updated = _add_role_to_workflow(Path(target_workflow["path"]), doc_id)
        for rid in attach_list:
            role_path = Path(active_by_id[rid]["path"])
            if _attach_policy_to_role(role_path, doc_id):
                attached_roles.append(rid)
        if kind == "role" and starter_eval:
            evals_roles_dir = kdir.parent / "evals" / "roles"
            cand_eval = evals_roles_dir / f"{doc_id}.yaml"
            if not cand_eval.exists() or force:
                evals_roles_dir.mkdir(parents=True, exist_ok=True)
                cand_eval.write_text(
                    _render_starter_eval(doc_id, req_ids, list(forbidden or [])),
                    encoding="utf-8",
                )
                starter_eval_path = cand_eval

    if kind == "role":
        workflows_after = discover_workflows(kdir)
        listed_in_workflow = any(doc_id in (w.get("steps") or []) for w in workflows_after)
        if dry_run and target_workflow is not None:
            listed_in_workflow = True
        if not listed_in_workflow:
            warnings.append(
                f"role '{doc_id}' is not listed in any workflow's steps "
                f"(add it to a workflow or pass --add-to-workflow <workflow-id> so it can run live)."
            )

    exported = False
    verified_evals = False
    verified_traces = False
    dest = Path(export_dir) if export_dir is not None else _default_export_dir(kdir)

    if not dry_run and not no_export:
        from .export_ui import export_ui

        export_ui(dest, knowledge_dir=kdir)
        exported = True
        evals_rows = json.loads((dest / "evals.json").read_text(encoding="utf-8"))
        traces_rows = json.loads((dest / "traces.json").read_text(encoding="utf-8"))
        verified_evals = any(r.get("agent_id") == doc_id for r in evals_rows)
        verified_traces = any(t.get("agent_id") == doc_id for t in traces_rows)
        require_eval_presence = kind in ("role", "policy") or bool(wf_on_complete)
        if require_eval_presence and (not verified_evals or not verified_traces):
            missing_in = []
            if not verified_evals:
                missing_in.append("evals.json")
            if not verified_traces:
                missing_in.append("traces.json")
            raise RuntimeError(
                f"Verification failed: '{doc_id}' did not appear in {', '.join(missing_in)} under {dest}"
            )

    return {
        "id": doc_id,
        "type": kind,
        "path": str(target_path),
        "dry_run": dry_run,
        "rendered": rendered,
        "workflow_updated": workflow_updated,
        "attached_roles": attached_roles,
        "starter_eval_path": str(starter_eval_path) if starter_eval_path else None,
        "warnings": warnings,
        "exported": exported,
        "export_dir": str(dest),
        "verified_evals": verified_evals,
        "verified_traces": verified_traces,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -B -m pipeline.new_doc",
        description="Scaffold a validated role, policy, or workflow doc and verify it appears in evals.json and traces.json.",
    )
    parser.add_argument("kind", choices=["role", "policy", "workflow"], help="Document type to create.")
    parser.add_argument("id", help="Document ID (e.g. role-reviewer, policy-secrets, or quick-fix).")
    parser.add_argument("--title", default=None, help="Name shown in the dashboard (required for a role or policy).")
    parser.add_argument("--tags", action="append", default=[], help="Tags (repeatable or comma-separated).")
    parser.add_argument("--required-ids", action="append", default=[], help="Required doc IDs (role only; repeatable or comma-separated).")
    parser.add_argument("--allowed-tags", action="append", default=[], help="Allowed tags for note admission (role only).")
    parser.add_argument("--forbidden", action="append", default=[], help="Forbidden action substrings (role only).")
    parser.add_argument("--routing-keywords", action="append", default=[], help="Optional routing keywords (role only).")
    parser.add_argument("--model-hint", default=None, help="Optional model_hint (e.g. xai/grok-4.7#high).")
    parser.add_argument("--output-contract", default=None, help="Optional output_contract description (role only).")
    parser.add_argument("--steps", action="append", default=[], help="Ordered role steps (workflow only; repeatable or comma-separated).")
    parser.add_argument("--rework-roles", action="append", default=[], help="Roles allowed to trigger rework (workflow only).")
    parser.add_argument("--rework-target", default=None, help="Default rework target role (workflow only).")
    parser.add_argument("--on-complete", default=None, help="Optional on_complete JSON object or key=value pairs (workflow only).")
    parser.add_argument("--attach-roles", action="append", default=[], help="Role IDs to attach this policy to via required_ids (policy only).")
    parser.add_argument("--no-starter-eval", action="store_true", help="Skip creating starter evals/roles/<id>.yaml for new roles.")
    parser.add_argument("--owner", default="system", help="Document owner (default: system).")
    parser.add_argument("--source", default="internal", help="Document source (default: internal).")
    parser.add_argument("--confidence", type=float, default=None, help="Confidence in [0.0, 1.0] (default: 0.9 role/workflow, 0.95 policy).")
    parser.add_argument("--effective-from", default=None, help="Effective start date YYYY-MM-DD (default: today).")
    parser.add_argument("--effective-to", default=None, help="Optional expiry date YYYY-MM-DD.")
    parser.add_argument("--supersedes", default=None, help="Optional ID of the doc this supersedes.")
    parser.add_argument("--body", default=None, help="Markdown body text.")
    parser.add_argument("--add-to-workflow", default=None, help="Workflow ID to append this role to (e.g. feature-delivery).")
    parser.add_argument("--knowledge-dir", type=Path, default=None, help="Override knowledge directory path.")
    parser.add_argument("--export-dir", type=Path, default=None, help="Override dashboard export directory path.")
    parser.add_argument("--no-export", action="store_true", help="Skip running pipeline.export_ui and verification.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print rendered doc without writing or exporting.")
    parser.add_argument("--force", action="store_true", help="Overwrite target file if it already exists.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    kdir = args.knowledge_dir if args.knowledge_dir is not None else _find_knowledge_dir()

    try:
        res = create_doc(
            kind=args.kind,
            doc_id=args.id,
            title=args.title,
            knowledge_dir=kdir,
            export_dir=args.export_dir,
            tags=_parse_list_args(args.tags),
            required_ids=_parse_list_args(args.required_ids),
            allowed_tags=_parse_list_args(args.allowed_tags),
            forbidden=_parse_list_args(args.forbidden),
            routing_keywords=_parse_list_args(args.routing_keywords),
            model_hint=args.model_hint,
            output_contract=args.output_contract,
            steps=_parse_list_args(args.steps),
            rework_roles=_parse_list_args(args.rework_roles),
            rework_target=args.rework_target,
            on_complete=args.on_complete,
            attach_roles=_parse_list_args(args.attach_roles),
            starter_eval=not bool(args.no_starter_eval),
            owner=args.owner,
            source=args.source,
            confidence=args.confidence,
            effective_from=args.effective_from,
            effective_to=args.effective_to,
            supersedes=args.supersedes,
            body=args.body,
            add_to_workflow=args.add_to_workflow,
            no_export=args.no_export,
            dry_run=args.dry_run,
            force=args.force,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    for w in res["warnings"]:
        print(f"WARNING: {w}", file=sys.stderr)

    if res["dry_run"]:
        print(f"[dry-run] Would write {res['path']}:")
        print(res["rendered"])
        return 0

    print(f"Created {res['type']} '{res['id']}' at {res['path']}")
    if res["workflow_updated"]:
        print(f"Added '{res['id']}' to workflow '{args.add_to_workflow}'")
    if res["attached_roles"]:
        print(f"Attached '{res['id']}' to roles: {', '.join(res['attached_roles'])}")
    if res["starter_eval_path"]:
        print(f"Created starter eval at {res['starter_eval_path']}")
    if res["exported"]:
        print(f"Verified '{res['id']}' in evals.json and traces.json under {res['export_dir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
