import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.environ.get("PYTHONPATH", "").split(";")[0])

from pipeline.role_injection_export import (
    discover_policies,
    discover_roles,
    records,
    traces,
)


def test_knowledge_document_link_cannot_escape_root(tmp_path):
    from pipeline.injector import build_pack
    from pipeline.role_injection_export import discover_active_docs

    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("---\nid: role-outside\ntype: role\n---\nExternal document", encoding="utf-8")
    try:
        (kdir / "external.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="escapes its root"):
        discover_active_docs(kdir)
    result = build_pack(kdir, "role-outside", "task")
    assert result["ok"] is False
    assert "escapes its root" in result["error"]


def test_records_cover_all_discovered_roles_and_policies():
    roles = discover_roles()
    policies = discover_policies()
    recs = records()
    assert len(recs) >= len(roles) * 3 + len(policies)

    by_agent: dict[str, list[dict]] = {}
    for r in recs:
        by_agent.setdefault(r["agent_id"], []).append(r)

    for role in roles:
        rid = role["id"]
        assert rid in by_agent, f"Missing eval records for role {rid}"
        admit = next((r for r in by_agent[rid] if r["task_id"] == f"{rid}: pack admission"), None)
        assert admit is not None
        assert admit["passed"] is True

    for policy in policies:
        pid = policy["id"]
        assert pid in by_agent, f"Missing eval records for policy {pid}"

    # Global injector invariants still present
    assert "injector" in by_agent


def test_traces_shape_and_sync():
    recs = records()
    trs = traces()
    assert len(trs) == len(recs)
    seen_ids: set[str] = set()
    for r, t in zip(recs, trs):
        assert t["agent_id"] == r["agent_id"]
        assert t["task_id"] == r["task_id"]
        assert t["passed"] == r["passed"]
        assert len(t.get("spans", [])) >= 2
        assert t["id"].startswith("injector-")
        assert t["id"] not in seen_ids
        seen_ids.add(t["id"])


def test_sidecar_yaml_and_wired_policy(tmp_path: Path):
    kdir = tmp_path / "knowledge"
    (kdir / "roles").mkdir(parents=True)
    edir = tmp_path / "evals" / "roles"
    edir.mkdir(parents=True)

    (kdir / "policy-secrets.md").write_text(
        """---
id: policy-secrets
type: policy
source: security
owner: system
confidence: 0.95
effective_from: 2026-01-01
tags: [security, secrets]
---
Never commit secrets.
""",
        encoding="utf-8",
    )
    (kdir / "roles" / "role-reviewer.md").write_text(
        """---
id: role-reviewer
type: role
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [review]
required_ids: [policy-secrets]
allowed_tags: [review]
forbidden: [edit-code]
---
Review code without editing.
""",
        encoding="utf-8",
    )
    (edir / "role-reviewer.yaml").write_text(
        """cases:
  - id: custom-auth-check
    name: custom secrets pack check
    task: review auth PR
    expect_injected: [role-reviewer, policy-secrets]
    actions: ["review diff cleanly"]
    expect_in_scope: true
""",
        encoding="utf-8",
    )

    recs = records(knowledge_dir=kdir, evals_dir=edir)
    trs = traces(knowledge_dir=kdir, evals_dir=edir)
    assert len(recs) == len(trs)

    pol_rec = next(r for r in recs if r["agent_id"] == "policy-secrets")
    assert pol_rec["passed"] is True

    custom_trace = next(t for t in trs if t["id"] == "injector-role-reviewer-custom-auth-check")
    assert custom_trace["passed"] is True
    assert custom_trace["agent_id"] == "role-reviewer"
