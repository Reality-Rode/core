"""Staged proposals are numbered, and each waits for the policies and roles it needs."""
from __future__ import annotations

import io
import json
import threading
from pathlib import Path

import pytest

from pipeline.authoring import discard_proposal, get_proposal, main, promote_proposal, stage_proposal
from pipeline.org_context import resolve_org
from pipeline.orgs import create
from pipeline.proposal_order import listed, move_proposal, plan, references


@pytest.fixture
def org(tmp_path: Path):
    create(tmp_path, "sample", "Sample", template="empty")
    return resolve_org(tmp_path, "sample")


def document(kind: str, key: str, body: str = "Text.", **fields) -> str:
    values = {"id": key, "type": kind, "title": "Sample " + key, "source": "internal", "owner": "team", "confidence": 0.9,
              "effective_from": "2026-01-01", "tags": ["sample"], **fields}
    return "---\n" + "".join(f"{name}: {json.dumps(value)}\n" for name, value in values.items()) + f"---\n\n{body}\n"


def stage(org, kind: str, key: str, body: str = "Text.", *, attach=None, pid=None, **fields) -> str:
    if kind == "role":
        fields = {"required_ids": [], "allowed_tags": [], **fields}
    return stage_proposal(
        kind=kind, target_id=key, artifact_markdown=document(kind, key, body, **fields), knowledge_dir=org.knowledge_dir,
        attach_roles=attach, proposal_id=pid, org=org,
    )["proposal"]["id"]


def chain(org) -> tuple[str, str, str]:
    """A policy, a role and a workflow that need each other, with the policy staged last."""
    role = stage(org, "role", "role-new", required_ids=["policy-new"])
    flow = stage(org, "workflow", "flow-new", steps=["role-new"])
    return stage(org, "policy", "policy-new"), role, flow


def approve(org, pid: str):
    review = get_proposal(org.knowledge_dir, pid, include_preview=True, org=org)
    return promote_proposal(org.knowledge_dir, pid, org=org, reviewed_revision=review["review_revision"])


def order(org) -> list[str]:
    places = plan(org.knowledge_dir, org)
    assert [place["position"] for place in places.values()] == list(range(1, len(places) + 1))
    return list(places)


def test_policies_then_roles_then_workflows_whatever_was_staged_first(org):
    policy, role, flow = chain(org)
    assert order(org) == [policy, role, flow]
    places = plan(org.knowledge_dir, org)
    assert [item["id"] for item in places[role]["waiting_on"]] == [policy]
    assert [item["id"] for item in places[flow]["waiting_on"]] == [role]
    assert get_proposal(org.knowledge_dir, role, include_preview=True, org=org)["order"] == places[role]

    for blocked, needed in ((flow, "role role-new"), (role, "policy policy-new")):
        with pytest.raises(ValueError, match=f"needs first: {needed}"):
            approve(org, blocked)
    for index, pid in enumerate((policy, role, flow)):
        assert order(org) == [policy, role, flow][index:]
        assert approve(org, pid)["ok"]
        org = resolve_org(org.code_root, org.org_id)
    assert order(org) == []


def test_discarding_a_needed_proposal_blocks_and_names_what_is_missing(org):
    policy, role, flow = chain(org)
    discard_proposal(org.knowledge_dir, policy)
    assert order(org) == [role, flow]
    assert plan(org.knowledge_dir, org)[role]["missing"] == [{"kind": "policy", "target_id": "policy-new"}]
    with pytest.raises(ValueError, match="neither live nor proposed: policy policy-new"):
        approve(org, role)
    assert approve(org, stage(org, "policy", "policy-new"))["ok"]
    assert approve(org, role)["ok"]


def test_a_live_role_with_an_old_missing_policy_can_still_be_edited(org):
    path = org.knowledge_dir / "roles" / "role-old.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document("role", "role-old", required_ids=["policy-gone"], allowed_tags=[]), encoding="utf-8")
    edit = stage(org, "role", "role-old", "Better text.", required_ids=["policy-gone"])
    assert plan(org.knowledge_dir, org)[edit]["missing"] == []
    assert approve(org, edit)["ok"]


def test_a_policy_cannot_be_attached_to_a_role_that_is_still_a_proposal(org):
    stage(org, "role", "role-new")
    with pytest.raises(ValueError, match="role-new is still a proposal. Add this policy to that role's required policies"):
        stage(org, "policy", "policy-new", attach=["role-new"])
    with pytest.raises(ValueError, match="Attachments must use active roles"):
        stage(org, "policy", "policy-new", attach=["role-unknown"])


def test_approving_a_policy_marks_the_older_role_edit_as_changed(org):
    assert approve(org, stage(org, "role", "role-live"))["ok"]
    org = resolve_org(org.code_root, org.org_id)
    edit = stage(org, "role", "role-live", "Better text.")
    other = stage(org, "role", "role-other")
    policy = stage(org, "policy", "policy-new", attach=["role-live"])
    assert not any(place["changed"] for place in plan(org.knowledge_dir, org).values())
    assert approve(org, policy)["ok"]
    places = plan(org.knowledge_dir, org)
    assert places[edit]["changed"] and not places[other]["changed"]


def test_a_role_edit_goes_before_a_policy_that_will_be_attached_to_it(org):
    assert approve(org, stage(org, "role", "role-live"))["ok"]
    org = resolve_org(org.code_root, org.org_id)
    policy = stage(org, "policy", "policy-new", attach=["role-live"])
    free = stage(org, "policy", "policy-free")
    edit = stage(org, "role", "role-live", "Better text.")
    other = stage(org, "role", "role-other")
    assert order(org).index(edit) < order(org).index(policy)
    assert order(org)[-1] == other and free in order(org)[:3]
    for pid in order(org):
        assert not plan(org.knowledge_dir, org)[pid]["changed"]
        assert approve(org, pid)["ok"]
    live = (org.knowledge_dir / "roles" / "role-live.md").read_text(encoding="utf-8")
    assert "policy-new" in live and "Better text." in live


def test_the_owner_can_put_the_policy_first_again(org):
    assert approve(org, stage(org, "role", "role-live"))["ok"]
    org = resolve_org(org.code_root, org.org_id)
    edit = stage(org, "role", "role-live", "Better text.")
    policy = stage(org, "policy", "policy-new", attach=["role-live"])
    assert order(org) == [edit, policy]
    assert move_proposal(org.knowledge_dir, policy, 1, [edit, policy], org) == order(org) == [policy, edit]


def test_a_workflow_that_lost_its_role_can_still_be_opened(org):
    role = stage(org, "role", "role-new")
    flow = stage(org, "workflow", "flow-new", steps=["role-new"])
    discard_proposal(org.knowledge_dir, role)
    review = get_proposal(org.knowledge_dir, flow, include_preview=True, org=org)
    assert review["order"]["missing"] == [{"kind": "role", "target_id": "role-new"}]
    assert "role-new" in review["diffs"]["workflows/flow-new.md"] and "review_revision" not in review
    with pytest.raises(ValueError, match="neither live nor proposed: role role-new"):
        promote_proposal(org.knowledge_dir, flow, org=org)
    assert discard_proposal(org.knowledge_dir, flow)["ok"]


def test_a_closed_workflow_can_be_opened_after_its_role_was_discarded(org):
    role = stage(org, "role", "role-new")
    flow = stage(org, "workflow", "flow-new", steps=["role-new"])
    for pid in (role, flow):
        discard_proposal(org.knowledge_dir, pid)
    review = get_proposal(org.knowledge_dir, flow, include_preview=True, org=org)
    assert "role-new" in review["diffs"]["workflows/flow-new.md"] and "workflow_error" not in review


def test_a_role_edit_that_waits_still_goes_before_a_policy_attached_to_it(org):
    assert approve(org, stage(org, "role", "role-live"))["ok"]
    org = resolve_org(org.code_root, org.org_id)
    attached = stage(org, "policy", "policy-attached", attach=["role-live"])
    needed = stage(org, "policy", "policy-needed")
    edit = stage(org, "role", "role-live", "Better text.", required_ids=["policy-needed"])
    assert order(org) == [needed, edit, attached]
    # The owner can still put the attached policy first.
    assert move_proposal(org.knowledge_dir, attached, 1, order(org), org) == order(org) == [attached, needed, edit]


def test_a_move_does_not_allow_a_conflict_that_came_later(org):
    assert approve(org, stage(org, "role", "role-live"))["ok"]
    org = resolve_org(org.code_root, org.org_id)
    policy = stage(org, "policy", "policy-new")
    edit = stage(org, "role", "role-live", "Better text.")
    alone = stage(org, "role", "role-alone")
    move_proposal(org.knowledge_dir, alone, 1, order(org), org)
    assert order(org) == [alone, policy, edit]
    stage(org, "policy", "policy-new", pid=policy, attach=["role-live"])
    assert order(org) == [alone, edit, policy]


def test_a_reviewed_policy_goes_before_changes_to_the_roles_that_use_it(org):
    for pid in (stage(org, "policy", "policy-live"), stage(org, "role", "role-live", required_ids=["policy-live"])):
        assert approve(org, pid)["ok"]
        org = resolve_org(org.code_root, org.org_id)
    attached = stage(org, "policy", "policy-new", attach=["role-live"])
    revision = stage_proposal(
        kind="policy", target_id="policy-live", artifact_markdown=document("policy", "policy-live", "Better text."),
        knowledge_dir=org.knowledge_dir, review_policy=True, org=org,
    )["proposal"]["id"]
    edit = stage(org, "role", "role-live", "Better text.", required_ids=["policy-live"])
    assert order(org) == [revision, edit, attached]
    review = get_proposal(org.knowledge_dir, revision, include_preview=True, org=org)["policy_review_revision"]
    assert promote_proposal(org.knowledge_dir, revision, org=org, reviewed_policy_revision=review)["ok"]
    for pid in (edit, attached):
        assert not plan(org.knowledge_dir, org)[pid]["changed"]
        assert approve(org, pid)["ok"]


def test_a_reviewed_policy_goes_before_others_that_attach_to_its_role(org):
    for pid in (stage(org, "policy", "policy-live"), stage(org, "role", "role-live")):
        assert approve(org, pid)["ok"]
        org = resolve_org(org.code_root, org.org_id)
    attached = stage(org, "policy", "policy-new", attach=["role-live"])
    user = stage(org, "role", "role-user", required_ids=["policy-live"])
    move_proposal(org.knowledge_dir, user, 1, order(org), org)
    revision = stage_proposal(
        kind="policy", target_id="policy-live", artifact_markdown=document("policy", "policy-live", "Better text."),
        attach_roles=["role-live"], knowledge_dir=org.knowledge_dir, review_policy=True, org=org,
    )["proposal"]["id"]
    assert order(org) == [revision, user, attached]


def test_two_reviewed_policies_for_one_role_do_not_block_each_other(org):
    for pid in (stage(org, "policy", "policy-one"), stage(org, "policy", "policy-two"), stage(org, "role", "role-a"),
                stage(org, "role", "role-b", required_ids=["policy-one"])):
        assert approve(org, pid)["ok"]
        org = resolve_org(org.code_root, org.org_id)
    attached = stage(org, "policy", "policy-new", attach=["role-b"])
    one, two = (stage_proposal(
        kind="policy", target_id=key, artifact_markdown=document("policy", key, "Better text."),
        attach_roles=["role-a"], knowledge_dir=org.knowledge_dir, review_policy=True, org=org,
    )["proposal"]["id"] for key in ("policy-one", "policy-two"))
    assert order(org).index(one) < order(org).index(attached) and two in order(org)


def test_a_broken_live_role_can_be_repaired(org):
    assert approve(org, stage(org, "role", "role-live"))["ok"]
    org = resolve_org(org.code_root, org.org_id)
    path = org.knowledge_dir / "roles" / "role-live.md"
    path.write_text("---\nid: [role-live\n---\nText.\n", encoding="utf-8")
    repair = stage(org, "role", "role-live", "Better text.")
    assert approve(org, repair)["ok"] and "Better text." in path.read_text(encoding="utf-8")


def test_either_proposal_for_a_role_satisfies_a_workflow(org):
    older, newer = stage(org, "role", "role-new"), stage(org, "role", "role-new", "Other text.")
    flow = stage(org, "workflow", "flow-new", steps=["role-new"])
    waiting = plan(org.knowledge_dir, org)[flow]["waiting_on"]
    assert len(waiting) == 1 and set(waiting[0]["any_of"]) == {older, newer}
    assert move_proposal(org.knowledge_dir, flow, 2, order(org), org)[1] == flow == order(org)[1]


def test_a_role_is_tested_with_its_proposed_policies(org):
    policy, role, _ = chain(org)
    review = get_proposal(org.knowledge_dir, role, include_preview=True, org=org)
    assert review["dry_run_summary"]["newly_failing"] == [] and list(review["diffs"]) == ["roles/role-new.md"]
    # Another draft that isn't active yet doesn't count.
    later = stage(org, "policy", "policy-new", effective_from="2999-01-01")
    assert get_proposal(org.knowledge_dir, role, include_preview=True, org=org)["dry_run_summary"]["newly_failing"] == []
    discard_proposal(org.knowledge_dir, later)
    discard_proposal(org.knowledge_dir, policy)
    assert get_proposal(org.knowledge_dir, role, include_preview=True, org=org)["dry_run_summary"]["newly_failing"]


def test_a_workflow_cannot_use_a_proposed_role_that_starts_later(org):
    flow_role = stage(org, "role", "role-new")
    flow = stage(org, "workflow", "flow-new", steps=["role-new"])
    stage(org, "role", "role-new", pid=flow_role, effective_from="2999-01-01")
    with pytest.raises(ValueError, match="Choose an active role"):
        stage(org, "workflow", "flow-other", steps=["role-new"])
    for _ in range(2):  # While the role is a proposal, and after it was approved.
        review = get_proposal(org.knowledge_dir, flow, include_preview=True, org=org)
        assert "Choose an active role" in review["workflow_error"] and review["diffs"]
        if review["order"]["waiting_on"]:
            assert approve(org, flow_role)["ok"]
            org = resolve_org(org.code_root, org.org_id)
    with pytest.raises(ValueError, match="Choose an active role"):
        promote_proposal(org.knowledge_dir, flow, org=org)


def test_a_workflow_edit_waits_for_a_role_that_has_to_be_added_again(org):
    for pid in (stage(org, "role", "role-back"), stage(org, "workflow", "flow-live", steps=["role-back"])):
        assert approve(org, pid)["ok"]
        org = resolve_org(org.code_root, org.org_id)
    (org.knowledge_dir / "roles" / "role-back.md").unlink()
    role = stage(org, "role", "role-back")
    edit = stage(org, "workflow", "flow-live", "Better text.", steps=["role-back"])
    assert [item["id"] for item in plan(org.knowledge_dir, org)[edit]["waiting_on"]] == [role]
    discard_proposal(org.knowledge_dir, role)
    assert plan(org.knowledge_dir, org)[edit]["missing"] == [{"kind": "role", "target_id": "role-back"}]
    assert get_proposal(org.knowledge_dir, edit, include_preview=True, org=org)["diffs"]


def test_a_workflow_waits_for_its_watchdog_role():
    workflow = {"steps": ["role-a"], "watchdog": {"role": "role-b"}, "required_ids": ["policy-a"]}
    assert references("workflow", workflow) == {("role", "role-a"), ("role", "role-b"), ("policy", "policy-a")}


def test_the_owner_can_reorder_but_not_ahead_of_a_dependency(org):
    policy, role, flow = chain(org)
    free = stage(org, "workflow", "flow-free", steps=["role-new"])
    alone = stage(org, "role", "role-alone")
    kdir = org.knowledge_dir
    assert order(org) == [policy, *sorted([role, alone], key=order(org).index), *sorted([flow, free], key=order(org).index)]
    move_proposal(kdir, alone, 1, order(org), org)
    assert order(org)[:2] == [alone, policy]
    with pytest.raises(ValueError, match="role role-new must stay first"):
        move_proposal(kdir, flow, 1, order(org), org)
    with pytest.raises(ValueError, match="policy policy-new must stay first"):
        move_proposal(kdir, policy, 5, order(org), org)
    with pytest.raises(ValueError, match="The order changed"):
        move_proposal(kdir, flow, 4, [policy, role, flow], org)
    for position in (0, 6, "1", True):
        with pytest.raises(ValueError, match="position"):
            move_proposal(kdir, flow, position, order(org), org)

    # A new policy joins the other policies, and the owner's move stays.
    late = stage(org, "policy", "policy-late")
    assert order(org)[:3] == [alone, policy, late] or order(org)[:3] == [alone, late, policy]
    # An edit that adds a dependency puts the needed proposal first again.
    stage(org, "role", "role-alone", pid=alone, required_ids=["policy-late"])
    assert order(org).index(late) < order(org).index(alone)
    (kdir / "proposals" / "order.json").write_text("not JSON", encoding="utf-8")
    assert order(org).index(policy) < order(org).index(role) < order(org).index(flow)


def test_list_and_move_commands_return_the_numbered_order(org, capsys, monkeypatch):
    policy, role, flow = chain(org)
    alone = stage(org, "role", "role-alone")
    discard_proposal(org.knowledge_dir, stage(org, "policy", "policy-closed"))
    command = ["--repo", str(org.code_root), "--org", org.org_id]
    assert main([*command, "list"]) == 0
    rows = json.loads(capsys.readouterr().out)["proposals"]
    assert [row.get("order", {}).get("position") for row in rows] == [1, 2, 3, 4, None]
    assert [row["id"] for row in rows[:4]] == order(org) and rows[3]["id"] == flow
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"id": alone, "position": 1, "order": order(org)})))
    assert main([*command, "order"]) == 0
    assert [row["id"] for row in json.loads(capsys.readouterr().out)["proposals"][:4]] == [alone, policy, role, flow]
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"id": alone})))
    assert main([*command, "order"]) == 1
    capsys.readouterr()


def test_two_approvals_at_once_keep_the_order(org):
    policy, role, _ = chain(org)
    reviews = {pid: get_proposal(org.knowledge_dir, pid, include_preview=True, org=org)["review_revision"] for pid in (policy, role)}
    start, results = threading.Barrier(2), {}

    def run(pid):
        start.wait()
        try:
            results[pid] = promote_proposal(org.knowledge_dir, pid, org=org, reviewed_revision=reviews[pid])["ok"]
        except (ValueError, RuntimeError, OSError) as error:
            results[pid] = str(error)

    threads = [threading.Thread(target=run, args=(pid,)) for pid in (role, policy)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    live = {pid: get_proposal(org.knowledge_dir, pid)["proposal"]["status"] == "promoted" for pid in (policy, role)}
    assert live[policy] or not live[role], results


def test_an_unreadable_draft_does_not_hide_the_others(org):
    policy, role, flow = chain(org)
    (org.knowledge_dir / "proposals" / role / "artifact.md").unlink()
    assert order(org) == [policy, role, flow]
    assert [row["id"] for row in listed(org.knowledge_dir, org, "staged")] == [policy, role, flow]


def test_each_organization_has_its_own_order(tmp_path, org):
    create(tmp_path, "second", "Second", template="empty")
    other = resolve_org(tmp_path, "second")
    chain(org)
    alone = stage(other, "policy", "policy-alone")
    assert order(other) == [alone]
