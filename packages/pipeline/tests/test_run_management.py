import json

import pytest

from pipeline import authoring, run_management as controls
from pipeline.org_context import resolve_org
from pipeline.workflow_access import WorkflowAccess
from pipeline.workflow_controller import provider_binding
from test_workflow_access import _fixture


@pytest.fixture
def setup(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    org = resolve_org(tmp_path)
    controller = WorkflowAccess(org).controller()
    controller.start("one", "Private description for this task", "managed")
    return org, controller


def rows(org, **filters):
    return controls.manage_runs(org, {"action": "list", **filters})["runs"]


def cancel(org, key="one", version=1):
    return controls.manage_runs(org, {"action": "cancel", "run_id": key, "expected_version": version})


def test_detect_drift_without_revoking_or_disclosing_task(setup):
    org, ctrl = setup
    initial = rows(org)
    assert initial[0]["health"] == "current"
    assert "Private description" not in json.dumps(initial)
    before = ctrl.inspect("one")
    with (org.knowledge_dir / "role-first.md").open("a", encoding="utf-8") as role:
        role.write("Updated guidance.")
    assert rows(org)[0]["health"] == "invalid"
    assert ctrl.inspect("one") == before
    assert cancel(org)["ok"]
    ended, = rows(org, run_id="one")
    assert ended["health"] == "ended" and ended["can_restart"] and not ended["can_cancel"]
    assert [e["type"] for e in ctrl.store.list_events("one")] == ["run_created", "cancelled"]
    with pytest.raises(controls.RunRequestError, match="ended"):
        cancel(org, version=2)


def test_blockers_match_publication_guard_for_multiple_runs(setup, monkeypatch):
    org, ctrl = setup
    ctrl.start("two", "Another task", "managed")
    ctrl.start("other", "Different workflow", "managed")
    with ctrl.store.transaction() as db:
        db.execute("UPDATE runs SET state=json_set(state,'$.workflow_id','other') WHERE run_id='other'")
    proposal = {"kind": "workflow", "target_id": "managed", "status": "staged", "id": "update"}
    monkeypatch.setattr(authoring, "get_proposal", lambda *a, **kw: {"proposal": proposal, "artifact_markdown": ""})
    for expected in (["two", "one"], ["one"]):
        assert [r["run_id"] for r in rows(org, proposal_id="update")] == expected
        with pytest.raises(ValueError, match="managed runs"):
            authoring.promote_proposal(org.knowledge_dir, "update", org=org, evals_dir=org.org_root / "evals")
        cancel(org, expected[0])
    assert rows(org, proposal_id="update") == []
    controls.check_publication(org, proposal, "")
    proposal.update(kind="policy", target_id="policy-new", attach_roles=["role-first"])
    assert [r["run_id"] for r in rows(org, proposal_id="update")] == ["other"]


def test_new_role_in_live_workflow_blocks_older_snapshot(setup):
    org, ctrl = setup
    doc = org.knowledge_dir / "workflows/managed.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace("role-first", "role-new"), encoding="utf-8")
    impact = controls.proposal_impact(org, {"kind": "role", "target_id": "role-new"})
    assert impact.blocks(ctrl.inspect("one"))
    assert not impact.blocks({**ctrl.inspect("one"), "revoked": True})
    assert not controls.proposal_impact(org, {"kind": "role", "target_id": "unrelated"}).blocks(ctrl.inspect("one"))


def test_cancel_running_invalidates_assignment_and_rejects_stale_click(setup):
    org, ctrl = setup
    ctrl.dispatch("one", expected_version=1, provider=provider_binding(org.org_id, "mock"))
    with pytest.raises(controls.RunRequestError, match="changed"):
        cancel(org)
    run = ctrl.inspect("one")
    assert run["status"] == "running" and run["assignment_ids"]
    assert cancel(org, version=run["version"])["ok"]
    assert not ctrl.inspect("one")["assignment_ids"]
    assert ctrl.inspect("one")["status"] == "cancelled"


def test_refuses_operator_and_scope_errors(setup, monkeypatch):
    org, ctrl = setup
    with monkeypatch.context() as no_operator:
        no_operator.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        with pytest.raises(controls.RunRequestError, match="operator"):
            cancel(org)
    for version in (True, 0, -1, "1"):
        with pytest.raises(controls.RunRequestError):
            cancel(org, version=version)
    for extra in ({"proposal_id": "../bad"}, {"org": "another"}, {"run_id": "--help"}):
        with pytest.raises(controls.RunRequestError):
            controls.manage_runs(org, {"action": "list", **extra})
    for field in ("repository_id", "organization_id"):
        with ctrl.store.transaction() as db:
            db.execute("UPDATE runs SET state=json_set(state,?,?) WHERE run_id='one'", ("$." + field, "another"))
        assert not rows(org)
        with pytest.raises(controls.RunRequestError, match="unavailable"):
            cancel(org)
    assert ctrl.store.get_run("one")["status"] == "ready"


def test_no_store_created_by_read(tmp_path):
    org = resolve_org(tmp_path)
    assert rows(org) == []
    assert not (org.data_dir / controls.STORE_FILENAME).exists()


def test_staged_policy_stays_blocked_until_cancellation(setup):
    org, ctrl = setup
    kdir, edir = org.knowledge_dir, org.org_root / "evals/roles"
    (kdir / "role-coordinator.md").write_text(
        "---\nid: role-coordinator\ntype: role\ntitle: Coordinator\nsource: internal\nowner: system\nconfidence: 0.9\n"
        "effective_from: 2026-01-01\ntags: [coordination]\nrequired_ids: []\n"
        "allowed_tags: [coordination]\nforbidden: [edit-code]\n---\nCoordinate work.\n", encoding="utf-8",
    )
    proposal = authoring.stage_proposal(
        kind="policy", target_id="policy-logging", knowledge_dir=kdir, evals_dir=edir,
        attach_roles=["role-coordinator"],
        artifact_markdown="""---
id: policy-logging
type: policy
title: Test policy
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
tags: [security]
---
Keep private details out of logs.
""",
    )["proposal"]
    pid = proposal["id"]
    # The attached role joined the current definition after the original run started.
    doc = kdir / "workflows/managed.md"
    doc.write_text(doc.read_text(encoding="utf-8").replace("role-first", "role-coordinator"), encoding="utf-8")
    assert [row["run_id"] for row in rows(org, proposal_id=pid)] == ["one"]
    with pytest.raises(controls.RunRequestError, match="managed runs"):
        authoring.promote_proposal(kdir, pid, org=org, evals_dir=edir)
    assert not (kdir / "policy-logging.md").exists()
    cancel(org)
    assert rows(org, proposal_id=pid) == []
    result = authoring.promote_proposal(kdir, pid, org=org, evals_dir=edir)
    assert result["proposal"]["status"] == "promoted"


def test_mandatory_policy_blocks_all_active_runs(setup):
    org, ctrl = setup
    impact = controls.proposal_impact(org, {"kind": "policy", "target_id": "policy-secrets"})
    assert impact.blocks(ctrl.inspect("one"))
    cancel(org)
    assert not impact.blocks(ctrl.inspect("one"))


def test_superseding_required_policy_blocks_list_and_promotion(setup):
    org, ctrl = setup
    edir = org.org_root / "evals/roles"
    proposal = authoring.stage_proposal(
        kind="policy", target_id="policy-new", knowledge_dir=org.knowledge_dir, evals_dir=edir,
        artifact_markdown="""---
id: policy-new
type: policy
title: Test policy
source: internal
owner: security
confidence: 0.95
effective_from: 2026-01-01
supersedes: policy-secrets
tags: [security]
---
Replace prior guidance.
""",
    )["proposal"]
    pid = proposal["id"]
    assert [r["run_id"] for r in rows(org, proposal_id=pid)] == ["one"]
    with pytest.raises(controls.RunRequestError, match="managed runs"):
        authoring.promote_proposal(org.knowledge_dir, pid, org=org, evals_dir=edir)
    assert not (org.knowledge_dir / "policy-new.md").exists()
    assert rows(org)[0]["health"] == "current"


def test_supersession_through_inactive_policy_is_checked(setup):
    org, ctrl = setup
    (org.knowledge_dir / "policy-middle.md").write_text(
        "---\nid: policy-middle\ntype: policy\neffective_from: 2099-01-01\n"
        "supersedes: policy-secrets\n---\nDeferred.\n", encoding="utf-8",
    )
    artifact = (
        "---\nid: policy-new\ntype: policy\ntitle: New policy\nsource: internal\nowner: team\nconfidence: 0.95\n"
        "effective_from: 2026-01-01\nsupersedes: policy-middle\ntags: [security]\n---\nReplacement.\n"
    )
    impact = controls.proposal_impact(org, {"kind": "policy", "target_id": "policy-new"}, artifact)
    assert impact.blocks(ctrl.inspect("one"))


def test_new_named_role_changes_roster_pinned_by_every_run(tmp_path):
    from pipeline.orgs import create
    from test_authoring import _stage_blank_org_role

    create(tmp_path, "blank", "Blank", template="empty")
    org = resolve_org(tmp_path, "blank")
    proposal = _stage_blank_org_role(org, "role-first")
    impact = controls.proposal_impact(org, proposal)
    unrelated = {"status": "ready", "workflow_id": "other", "spec": {"steps": []}}
    assert impact.blocks(unrelated)
    assert not impact.blocks({**unrelated, "status": "complete"})
