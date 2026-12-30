"""Read live dashboard projections without generating reports."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
import sys
from typing import Any, BinaryIO

from knowledge.store import KnowledgeStore

from .alignment import score_alignment
from .dashboard_export import (
    discover_data_dirs,
    load_live_runs,
    load_managed_workflow_traces,
    load_sessions,
    load_workflow_steps,
    load_workflows_catalog,
    split_run_id,
)
from .injector import build_pack, reuse_frontmatter
from .org_context import resolve_org
from .org_resolver import OrgPaths, find_code_root, validate_slug
from .redaction import redact_obj, redact_text


def _generated_at() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def default_workflow(org: OrgPaths | None) -> str | None:
    return org.manifest.default_workflow if org is not None and org.manifest else "feature-delivery"


def load_workflow_runs(
    data_dirs: list[Path], *, org_id: str, managed_ids: frozenset[str],
) -> list[dict[str, Any]]:
    """Load legacy runs after removing managed compatibility views."""
    live_runs = load_live_runs(data_dirs, org_id=org_id)
    if managed_ids:
        live_runs = [
            row for row in live_runs
            if str(row.get("workflow_run_id") or "") not in managed_ids
            and split_run_id(str(row.get("id") or ""))[0] not in managed_ids
        ]
    return live_runs


def project_knowledge(
    kdir: Path, consult_counts: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Project published knowledge rows, optionally including observed consult counts."""
    kdocs: list[dict[str, Any]] = []
    try:
        store = KnowledgeStore(kdir)
        for doc in store.search():
            content = getattr(doc, "_content", "") or ""
            if len(content) > 2048:
                content = content[:2048]
            kdocs.append(
                {
                    "id": doc.id,
                    "type": getattr(doc, "type", "doc"),
                    "owner": getattr(doc, "owner", ""),
                    "confidence": getattr(doc, "confidence", 0.0),
                    "tags": getattr(doc, "tags", []),
                    **({"title": redact_text(doc.title)} if doc.type == "policy" and doc.title else {}),
                    **({"description": redact_text(doc.description)}
                       if doc.type == "policy" and doc.description else {}),
                    "source": getattr(doc, "source", ""),
                    "effective_from": str(getattr(doc, "effective_from", "")),
                    "content": content,
                    **({"consult_count": int(consult_counts.get(doc.id, 0))}
                       if consult_counts is not None else {}),
                }
            )
    except Exception:
        kdocs = []
    return kdocs


def _team_views(kdir: Path, examples: Path | None, active_roles, org_id: str, excluded_ids=()) -> dict:
    """Project definitions independently of run history and of other organizations."""
    from .orgs import validate_template_tree
    from .team_maps import build_team_map, build_template_map

    views = {}
    try:
        views["current"] = build_team_map(
            kdir, active_role_ids=active_roles, organization_id=org_id, excluded_ids=excluded_ids,
        )
    except (OSError, ValueError):
        pass
    if examples is not None:
        for name in ("base-software-dev", "game-dev-studio"):
            template = examples / name
            try:
                validate_template_tree(template)
                if (template / "template.yaml").is_file():
                    views[name] = build_template_map(template)
            except (OSError, ValueError):
                continue
    return views


def project_team_catalog(
    kdir: Path, repo_root: Path, org: OrgPaths | None, *, use_default_settings: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return public team definitions and the subset usable for run attribution."""
    org_id = org.org_id if org is not None else "default"
    manifest = org.manifest if org is not None else None
    active_roles = manifest.active_roles if manifest else None
    catalog: dict[str, Any] = {}
    try:
        examples = repo_root / "templates" if use_default_settings else None
        catalog["team_maps"] = _team_views(kdir, examples, active_roles, org_id, manifest.excluded_ids if manifest else ())
    except Exception:
        # A malformed definition must not suppress otherwise usable run history.
        catalog["team_maps"] = {}
    from .team_maps import export_teams, installed_teams

    history_teams: list[dict] = []
    current_team_map = catalog["team_maps"].get("current", {})
    if catalog["team_maps"] and (manifest is not None or use_default_settings):
        team_root = repo_root if use_default_settings else org.org_root
        try:
            teams, writable = installed_teams(team_root, manifest)
        except ValueError:
            # Preserve manifest teams for display, with no inferred history when
            # the local directory could contain another workflow membership.
            teams, writable = list(manifest.teams) if manifest else None, set()
            catalog_valid = False
        else:
            catalog_valid = manifest is None or manifest.status == "active"
        if teams is not None:
            catalog["teams"] = export_teams(teams, current_team_map)
            if catalog_valid:
                history_teams = catalog["teams"]
            # Only locally installed teams with workflow-derived membership
            # can accept an explicit assignment from Studio.
            catalog["workflow_assignment_team_ids"] = [
                team["id"] for team in catalog["teams"] if catalog_valid and team["id"] in writable
            ]
    return catalog, history_teams


def project_workflow_history(
    kdir: Path, data_dirs: list[Path], live_runs: list[dict[str, Any]], *,
    org: OrgPaths | None, managed_runs: list[dict[str, Any]], managed_ids: frozenset[str],
) -> dict[str, Any]:
    """Project legacy sessions and managed workflow runs together."""
    org_id = org.org_id if org is not None else "default"
    workflow_id = default_workflow(org)
    workflows_catalog = load_workflows_catalog(kdir, org_id=org_id)
    workflow_steps = next(
        (workflow["steps"] for workflow in workflows_catalog if workflow["id"] == workflow_id),
        [],
    )
    if not workflow_steps and workflow_id is not None:
        workflow_steps = load_workflow_steps(kdir, workflow_id)
    sessions = load_sessions(
        data_dirs, live_runs, workflow_steps, knowledge_dir=kdir,
        org_id=org_id,
        managed_ids=managed_ids, workflows_catalog=workflows_catalog,
    )
    wf: dict[str, Any] = {}
    if sessions:
        wf = dict(sessions[0])
    elif not managed_runs and workflow_steps:
        pack = build_pack(kdir, role_id=workflow_steps[0], task="plan a feature", budget_notes=4)
        forbidden = pack.get("forbidden", [])
        alignment = score_alignment(
            forbidden,
            [],
            pack.get("required_ids", []),
            pack.get("injected_ids", []),
        )
        wf = {
            "workflow_id": workflow_id,
            "step": "plan" if workflow_id == "feature-delivery" else 0,
            "role_id": pack.get("role_id"),
            "model_hint": pack.get("model_hint"),
            "model_hints": pack.get("model_hints") or {},
            "injected_ids": pack.get("injected_ids", []),
            "omitted_ids": pack.get("omitted_ids", []),
            "alignment": alignment,
            "steps": [
                {"index": idx, "role_id": role, "status": "current" if idx == 0 else "pending"}
                for idx, role in enumerate(workflow_steps)
            ],
            "turns": [],
        }
    wf.update(sessions=sessions, workflows=workflows_catalog, managed_runs=managed_runs,
              default_workflow=workflow_id)
    return wf


def finish_workflow(
    wf: dict[str, Any], kdir: Path, repo_root: Path, org: OrgPaths | None, *,
    use_default_settings: bool,
) -> dict[str, Any]:
    from .team_maps import workflow_team_id

    org_id = org.org_id if org is not None else "default"
    wf["generated_at"] = _generated_at()
    wf = redact_obj(wf)
    catalog, history_teams = project_team_catalog(kdir, repo_root, org, use_default_settings=use_default_settings)
    wf.update(catalog)
    current_team_map = wf["team_maps"].get("current", {})
    managed_workflows = {
        workflow["id"] for workflow in current_team_map.get("workflows", [])
        if workflow["communication"] is not None
    }
    for run in wf.get("managed_runs", []):
        # New snapshots pin their attribution, including an explicit null.
        # Infer only for pre-attribution records, in the public projection.
        if "team_id" not in run:
            run["team_id"] = (
                workflow_team_id(history_teams, run["workflow_id"])
                if run["organization_id"] == org_id and run["workflow_id"] in managed_workflows else None
            )
    return wf


def _visible_orgs(code_root: Path) -> list[dict[str, str]]:
    from .orgs import list_orgs
    from .team_maps import _plain

    return [
        {"id": row["id"], "name": _plain(row["name"], 100) or row["id"]}
        for row in list_orgs(code_root)
        if row["valid"] and redact_text(row["id"]) == row["id"]
    ]


@reuse_frontmatter()
def project_request(code_root: Path, request: object) -> list[dict[str, str]] | dict[str, Any]:
    """Resolve the current organization and build only the requested projection."""
    if not isinstance(request, dict) or request.keys() - {"org", "kind"}:
        raise ValueError("Invalid request")
    kind = request.get("kind")
    if kind not in ("catalog", "workflow", "orgs"):
        raise ValueError("Invalid projection")
    if kind == "orgs":
        if "org" in request:
            validate_slug(request["org"])
        return _visible_orgs(code_root)

    org = resolve_org(code_root, validate_slug(request.get("org")))
    from .authoring import require_complete_library

    kdir = org.knowledge_dir
    require_complete_library(kdir)
    is_default = org.org_id == "default"
    if kind == "catalog":
        teams, _ = project_team_catalog(kdir, code_root, org, use_default_settings=is_default)
        workflow = redact_obj({
            "workflows": load_workflows_catalog(kdir, org_id=org.org_id),
            "default_workflow": default_workflow(org),
            "generated_at": _generated_at(),
        })
        workflow.update(teams)
        knowledge = redact_obj(project_knowledge(kdir))
        require_complete_library(kdir)
        return {"workflow": workflow, "knowledge": knowledge}

    data_dirs = discover_data_dirs(code_root, data_dir=None if is_default else org.data_dir)
    managed_runs, managed_ids = load_managed_workflow_traces(data_dirs, org_id=org.org_id)
    live_runs = load_workflow_runs(data_dirs, org_id=org.org_id, managed_ids=managed_ids)
    workflow = project_workflow_history(
        kdir, data_dirs, live_runs, org=org, managed_runs=managed_runs, managed_ids=managed_ids,
    )
    return finish_workflow(workflow, kdir, code_root, org, use_default_settings=is_default)


_REQUEST_LIMIT = 4096
_UNAVAILABLE = b'{"ok":false,"error":"unavailable"}'


def serve(code_root: Path, source: BinaryIO, sink: BinaryIO) -> None:
    """Serve independent requests, emitting exactly one ASCII JSON response per line."""
    while line := source.readline(_REQUEST_LIMIT + 1):
        response = _UNAVAILABLE
        if len(line) > _REQUEST_LIMIT:
            while line and not line.endswith(b"\n"):
                line = source.readline(_REQUEST_LIMIT + 1)
        else:
            try:
                data = project_request(code_root, json.loads(line))
                response = json.dumps(
                    {"ok": True, "data": data}, ensure_ascii=True, allow_nan=False, separators=(",", ":"),
                ).encode("ascii")
            except Exception:
                # Files may change during a read. Keep diagnostics out of the protocol.
                pass
        sink.write(response + b"\n")
        sink.flush()


def main() -> None:
    serve(find_code_root(), sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
