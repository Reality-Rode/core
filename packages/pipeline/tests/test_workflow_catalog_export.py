"""Tests for workflow catalog export, per-session workflow steps, and proposals exclusion."""
from __future__ import annotations

import json
from pathlib import Path

from pipeline.dashboard_export import load_sessions, load_workflows_catalog
from pipeline.export_ui import export_ui
from pipeline.role_injection_export import discover_active_docs, traces as role_traces
from pipeline.schema import WorkflowCatalogRow


def _seed_export_fixture(tmp_path: Path) -> tuple[Path, Path]:
    kdir = tmp_path / "knowledge"
    (kdir / "roles").mkdir(parents=True)
    (kdir / "workflows").mkdir(parents=True)
    ddir = tmp_path / "data"
    (ddir / "role-sessions").mkdir(parents=True)

    (kdir / "policy-auth.md").write_text(
        """---
id: policy-auth
type: policy
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security]
---

Use OAuth2.
""",
        encoding="utf-8",
    )
    (kdir / "policy-pr-changelist.md").write_text(
        """---
id: policy-pr-changelist
type: policy
source: internal
owner: system
confidence: 0.95
effective_from: 2026-01-01
tags: [coordination]
---

Keep CHANGELIST.md updated.
""",
        encoding="utf-8",
    )
    (kdir / "roles" / "role-planner.md").write_text(
        """---
id: role-planner
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [planning]
required_ids: [policy-auth]
allowed_tags: [planning]
forbidden: [edit-code]
---

Plan tasks.
""",
        encoding="utf-8",
    )
    (kdir / "roles" / "role-coordinator.md").write_text(
        """---
id: role-coordinator
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [coordination]
required_ids: [policy-auth, policy-pr-changelist]
allowed_tags: [coordination]
forbidden: [edit-code]
---

Coordinate tasks.
""",
        encoding="utf-8",
    )
    (kdir / "workflows" / "feature-delivery.md").write_text(
        """---
id: feature-delivery
type: workflow
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [workflow]
steps: [role-planner, role-coordinator]
on_complete:
  hook: pr-changelist
  changelist: CHANGELIST.md
---

Default feature delivery workflow.
""",
        encoding="utf-8",
    )
    (kdir / "workflows" / "quick-plan.md").write_text(
        """---
id: quick-plan
type: workflow
source: internal
owner: team
confidence: 0.9
effective_from: 2026-01-01
tags: [workflow]
steps: [role-planner]
rework_roles: [role-planner]
rework_target: role-planner
on_complete:
  hook: notify
---

Quick planning workflow.
""",
        encoding="utf-8",
    )
    # Staged proposal that must be excluded
    prop = kdir / "proposals" / "p1"
    prop.mkdir(parents=True)
    (prop / "artifact.md").write_text(
        """---
id: policy-staged-only
type: policy
source: internal
owner: team
confidence: 0.9
effective_from: 2026-01-01
tags: [security]
---

Must not appear in active docs.
""",
        encoding="utf-8",
    )
    # Session on quick-plan workflow
    (ddir / "role-sessions" / "sess-qp.json").write_text(
        json.dumps(
            {
                "session_id": "sess-qp",
                "workflow_id": "quick-plan",
                "step": 0,
                "role_id": "role-planner",
                "task": "quick plan task",
                "turn": 1,
                "completed": False,
                "updated_at": "2026-12-26T10:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    return kdir, ddir


def test_discover_active_docs_excludes_proposals_and_exposes_workflow_fields(tmp_path: Path) -> None:
    kdir, _ = _seed_export_fixture(tmp_path)
    docs = discover_active_docs(kdir)
    ids = {d["id"] for d in docs}
    assert "policy-staged-only" not in ids
    qp = next(d for d in docs if d["id"] == "quick-plan")
    assert qp["rework_roles"] == ["role-planner"]
    assert qp["rework_target"] == "role-planner"
    assert qp["on_complete"] == {"hook": "notify"}


def test_on_complete_generalized_and_preserves_feature_delivery_trace_id(tmp_path: Path) -> None:
    kdir, _ = _seed_export_fixture(tmp_path)
    tr = role_traces(kdir)
    trace_ids = {t["id"] for t in tr}
    assert "injector-feature-delivery-on-complete-pr-changelist" in trace_ids
    assert "injector-quick-plan-on-complete-notify" in trace_ids


def test_export_ui_includes_workflows_catalog_and_per_session_steps(tmp_path: Path) -> None:
    kdir, ddir = _seed_export_fixture(tmp_path)
    catalog = load_workflows_catalog(kdir)
    assert len(catalog) == 2
    for row in catalog:
        WorkflowCatalogRow.model_validate(row)

    sessions = load_sessions([ddir], [], ["role-planner", "role-coordinator"], knowledge_dir=kdir)
    assert len(sessions) == 1
    assert sessions[0]["workflow_id"] == "quick-plan"
    assert [s["role_id"] for s in sessions[0]["steps"]] == ["role-planner"]

    out_dir = tmp_path / "out"
    export_ui(out_dir, knowledge_dir=kdir, data_dir=ddir)
    wf_json = json.loads((out_dir / "workflow.json").read_text(encoding="utf-8"))
    assert "workflows" in wf_json
    assert {w["id"] for w in wf_json["workflows"]} == {"feature-delivery", "quick-plan"}
