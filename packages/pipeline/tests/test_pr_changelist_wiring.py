"""Wiring checks for policy-pr-changelist and the feature-delivery on_complete hook."""

from __future__ import annotations

import shutil
from pathlib import Path
import yaml

from pipeline.injector import build_pack
from pipeline.role_injection_export import discover_policies, discover_roles, records, traces
from pipeline.session_hook import load_workflow_on_complete

REPO_ROOT = Path(__file__).resolve().parents[3]
KDIR = REPO_ROOT / "knowledge"
WF_TRACE = "injector-feature-delivery-on-complete-pr-changelist"
WF_TASK = "feature-delivery: on_complete pr-changelist wired with policy-pr-changelist"
POLICY = "policy-pr-changelist"


def _wf_trace(kdir: Path) -> dict:
    matches = [t for t in traces(knowledge_dir=kdir) if t["id"] == WF_TRACE]
    assert len(matches) == 1, f"expected one {WF_TRACE} trace, got {len(matches)}"
    return matches[0]


def _wf_record(kdir: Path) -> dict:
    matches = [r for r in records(knowledge_dir=kdir) if r["task_id"] == WF_TASK]
    assert len(matches) == 1
    return matches[0]


def _copy_knowledge(tmp_path: Path) -> Path:
    kdir = tmp_path / "knowledge"
    shutil.copytree(KDIR, kdir)
    return kdir


def test_feature_delivery_workflow_eval_exists_and_passes() -> None:
    tr = _wf_trace(KDIR)
    assert tr["agent_id"] == "feature-delivery"
    assert tr["task_id"] == WF_TASK
    assert tr["passed"] is True, tr["reason"]
    assert POLICY in tr["spans"][0]["injected_ids"]
    rec = _wf_record(KDIR)
    assert rec["agent_id"] == "feature-delivery"
    assert rec["passed"] is True
    assert rec["faults"] == []


def test_policy_pr_changelist_eval_passes_and_is_wired() -> None:
    recs = [
        r
        for r in records(knowledge_dir=KDIR)
        if r["agent_id"] == POLICY and r["task_id"] == f"{POLICY}: active role injection"
    ]
    assert len(recs) == 1
    assert recs[0]["passed"] is True
    assert "policy-unwired" not in recs[0]["faults"]
    assert POLICY in [p["id"] for p in discover_policies(KDIR)]


def test_role_coordinator_injects_policy_pr_changelist() -> None:
    coordinator = next(r for r in discover_roles(KDIR) if r["id"] == "role-coordinator")
    assert POLICY in coordinator["required_ids"]
    pack = build_pack(KDIR, "role-coordinator", "split the plan into tasks")
    assert pack["ok"] is True
    assert POLICY in pack["injected_ids"]


def test_other_active_roles_omit_policy_pr_changelist() -> None:
    others = [r["id"] for r in discover_roles(KDIR) if r["id"] != "role-coordinator"]
    assert "role-implementer" in others
    assert len(others) >= 6
    for rid in others:
        pack = build_pack(KDIR, rid, f"execute {rid} task")
        assert pack["ok"] is True
        assert POLICY not in pack["injected_ids"], f"{POLICY} leaked into {rid}"
        assert POLICY not in pack["required_ids"], f"{POLICY} required by {rid}"


def test_feature_delivery_on_complete_hook_loaded() -> None:
    cfg = load_workflow_on_complete(KDIR, "feature-delivery")
    assert cfg is not None
    assert cfg["hook"] == "pr-changelist"
    assert cfg["changelist"] == "CHANGELIST.md"


def test_workflow_eval_fails_when_on_complete_missing(tmp_path: Path) -> None:
    kdir = _copy_knowledge(tmp_path)
    wf = kdir / "workflows" / "feature-delivery.md"
    text = wf.read_text(encoding="utf-8")
    start = text.index("on_complete:")
    end = text.index("---", start)
    wf.write_text(text[:start] + text[end:], encoding="utf-8")
    tr = _wf_trace(kdir)
    assert tr["passed"] is False
    assert "on_complete is missing" in tr["reason"]
    assert "workflow-on-complete-unwired" in _wf_record(kdir)["faults"]


def test_workflow_eval_fails_when_hook_wrong(tmp_path: Path) -> None:
    kdir = _copy_knowledge(tmp_path)
    wf = kdir / "workflows" / "feature-delivery.md"
    text = wf.read_text(encoding="utf-8")
    assert "hook: pr-changelist" in text
    wf.write_text(text.replace("hook: pr-changelist", "hook: something-else"), encoding="utf-8")
    tr = _wf_trace(kdir)
    assert tr["passed"] is False
    assert "something-else" in tr["reason"]


def test_workflow_eval_fails_when_coordinator_not_wired(tmp_path: Path) -> None:
    kdir = _copy_knowledge(tmp_path)
    role = kdir / "roles" / "role-coordinator.md"
    text = role.read_text(encoding="utf-8")
    _, frontmatter, body = text.split("---", 2)
    metadata = yaml.safe_load(frontmatter)
    assert POLICY in metadata["required_ids"]
    metadata["required_ids"].remove(POLICY)
    role.write_text("---\n" + yaml.safe_dump(metadata, sort_keys=False) + "---" + body, encoding="utf-8")
    tr = _wf_trace(kdir)
    assert tr["passed"] is False
    assert "missing from role-coordinator required_ids" in tr["reason"]
    assert "policy-unwired" in _wf_record(kdir)["faults"]


def test_workflow_eval_fails_when_policy_inactive(tmp_path: Path) -> None:
    kdir = _copy_knowledge(tmp_path)
    (kdir / "policy-pr-changelist.md").unlink()
    tr = _wf_trace(kdir)
    assert tr["passed"] is False
    assert "not an active policy" in tr["reason"]
    assert "policy-unwired" in _wf_record(kdir)["faults"]
