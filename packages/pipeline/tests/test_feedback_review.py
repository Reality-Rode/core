"""Verify the user-visible approval boundary with copies of synthetic roles."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from shutil import copytree

import pytest
import yaml

from pipeline import authoring, feedback_review
from pipeline.injector import build_pack
from pipeline.org_context import resolve_org
from pipeline.role_feedback import capture_feedback
from pipeline.workflow_controller import STORE_FILENAME
from pipeline.workflow_store import WorkflowStore


FIXTURE = Path(__file__).resolve().parents[3] / "evals/injection_suite/fixtures/basic_pack"
RULE = "Provide a minimal reproduction for each bug finding."


@pytest.fixture
def org(tmp_path):
    copytree(FIXTURE, tmp_path / "knowledge")
    return resolve_org(tmp_path)


def capture(org, request_id="request-1", rule=RULE):
    state = {"session_id": "chat", "role_id": "role-coordinator", "workflow_id": "feature-delivery",
             "org_id": org.org_id, "team_id": None, "completed": False}
    return capture_feedback(org, state, {"request_id": request_id, "role": "Reviewer", "rule": rule})


def review(org, pid):
    return authoring.get_proposal(org.knowledge_dir, pid, include_preview=True)


def receipt(detail):
    return {"id": detail["proposal"]["id"], "revision": detail["feedback_review_revision"]}


def live(org):
    return {p.relative_to(org.knowledge_dir).as_posix(): p.read_bytes()
            for p in org.knowledge_dir.rglob("*.md") if "proposals" not in p.relative_to(org.knowledge_dir).parts}


def instructions(org, role):
    return build_pack(org.knowledge_dir, role, "Review testing security bugs")["injected_ids"]


def test_approve_exact_revision_only_then_inject_once_in_one_role(org):
    before = live(org)
    peer = org.code_root / "orgs" / "peer"
    copytree(FIXTURE, peer / "knowledge")
    (peer / "org.yaml").write_text(yaml.safe_dump({
        "id": "peer", "name": "Peer", "active_roles": ["role-coordinator", "role-reviewer"],
        "default_workflow": "feature-delivery",
    }), encoding="utf-8")
    peer_org = resolve_org(org.code_root, "peer")
    other = live(peer_org)
    prior = {r: instructions(org, r) for r in ("role-reviewer", "role-tester", "role-security-reviewer")}
    result = capture(org)
    pid = result["id"]
    assert result["review_url"] == f"http://127.0.0.1:5173/o/default/studio?tab=proposals&proposal={pid}"
    assert [x["id"] for x in authoring.list_proposals(org.knowledge_dir, "staged")] == [pid]
    detail = review(org, pid)
    policy = detail["proposal"]["target_id"]
    assert set(detail["diffs"]) == {policy + ".md", "roles/role-reviewer.md"}
    assert detail["proposal"]["attach_roles"] == ["role-reviewer"]
    assert live(org) == before
    assert {r: instructions(org, r) for r in prior} == prior
    with pytest.raises(ValueError, match="owner approval"):
        authoring.promote_proposal(org.knowledge_dir, pid, confirm_security_weakening=True)
    with pytest.raises(ValueError, match="re-staged"):
        authoring.stage_proposal(kind="policy", target_id="policy-elsewhere", proposal_id=pid,
                                knowledge_dir=org.knowledge_dir, artifact_markdown="override")
    with pytest.raises(ValueError, match="reserved"):
        authoring.stage_proposal(kind="policy", target_id=policy, knowledge_dir=org.knowledge_dir,
                                artifact_markdown=detail["artifact_markdown"])
    with pytest.raises((ValueError, FileNotFoundError)):
        feedback_review.approve_feedback(peer_org, receipt(detail))
    for req in [{"id": pid}, {**receipt(detail), "revision": "a" * 64}, {**receipt(detail), "role": "role-tester"}]:
        with pytest.raises(ValueError):
            feedback_review.approve_feedback(org, req)
    assert live(org) == before
    approved = feedback_review.approve_feedback(org, receipt(detail))
    assert approved["proposal"]["status"] == "promoted"
    assert approved["proposal"]["revision_history"][-1]["action"] == "owner-approved"
    assert instructions(org, "role-reviewer").count(policy) == 1
    assert instructions(org, "role-tester") == prior["role-tester"]
    assert instructions(org, "role-security-reviewer") == prior["role-security-reviewer"]
    assert live(peer_org) == other
    assert {k for k, v in live(org).items() if before.get(k) != v} == set(detail["diffs"])
    with pytest.raises(ValueError):
        feedback_review.approve_feedback(org, receipt(detail))
    assert capture(org)["status"] == "promoted"
    assert capture(org, "new-request")["status"] == "active"
    assert not authoring.list_proposals(org.knowledge_dir, "staged")


def test_deduplicate_concurrent_submissions_and_keep_discarded_receipts(org):
    before = live(org)
    with ThreadPoolExecutor(max_workers=2) as pool:
        left, right = list(pool.map(lambda key: capture(org, key), ("a", "b")))
    assert left["id"] == right["id"]
    assert sorted([left["duplicate"], right["duplicate"]]) == [False, True]
    detail = review(org, left["id"])
    assert capture(org, "c", RULE.replace(" ", "  "))["id"] == left["id"]
    assert receipt(review(org, left["id"])) == receipt(detail)
    with pytest.raises(ValueError, match="already used"):
        capture(org, "a", "Something genuinely different.")
    authoring.discard_proposal(org.knowledge_dir, left["id"])
    for key in ("a", "b", "c"):
        assert capture(org, key)["status"] == "discarded"
    with pytest.raises(ValueError):
        feedback_review.approve_feedback(org, receipt(detail))
    assert not authoring.list_proposals(org.knowledge_dir, "staged")
    assert live(org) == before


def test_pending_duplicate_and_retry_are_bound_to_their_origin_scope(org):
    workflows = org.knowledge_dir / "workflows"
    workflows.mkdir()
    (workflows / "feature-delivery.md").write_text(authoring._render_doc({
        "id": "feature-delivery", "type": "workflow", "source": "fixture", "owner": "benchmark",
        "confidence": 1, "effective_from": "2020-01-01", "steps": ["role-coordinator", "role-reviewer"],
    }, "Synthetic workflow."), encoding="utf-8")
    unmanaged = capture(org)
    state = {"session_id": "chat", "role_id": "role-coordinator", "workflow_id": "feature-delivery",
             "org_id": org.org_id, "team_id": None, "completed": False}

    def managed(key):
        return capture_feedback(org, state, {"request_id": key, "role": "Reviewer", "rule": RULE},
                                managed=True, managed_roles={"role-coordinator", "role-reviewer"})

    with pytest.raises(ValueError, match="already used"):
        managed("request-1")
    proposal = managed("managed")
    assert proposal["id"] != unmanaged["id"]
    assert not proposal["duplicate"]
    assert managed("managed-retry")["id"] == proposal["id"]
    assert capture(org, "unmanaged-retry")["id"] == unmanaged["id"]


def install_attached_policy(org, rule, **fields):
    kdir = org.knowledge_dir
    path = kdir / "roles" / "role-reviewer.md"
    path.write_text(authoring._attached_role_text(path.read_text(encoding="utf-8"), "policy-example"),
                    encoding="utf-8")
    policy_fields = {"type": "policy", "id": "policy-example", "source": "fixture", "owner": "benchmark",
                     "confidence": 1, "effective_from": "2020-01-01", **fields}
    (kdir / "policy-example.md").write_text(authoring._render_doc(policy_fields, rule), encoding="utf-8")
    return policy_fields


@pytest.mark.parametrize("fields", [
    {"effective_from": "9999-01-01"}, {"effective_to": "2021-01-01"}, {"active": False},
    {"organization_id": "elsewhere"}, {"preview_only": True},
])
def test_ineligible_attached_rule_does_not_suppress_capture(org, fields):
    install_attached_policy(org, RULE, **fields)
    proposed = capture(org)
    assert proposed["status"] == "staged"
    assert not proposed["duplicate"]


@pytest.mark.parametrize(("effective", "status"), [("2021-01-01", "staged"), ("9999-01-01", "active")])
def test_only_effective_successor_supersedes_attached_rule(org, effective, status):
    fields = install_attached_policy(org, RULE)
    (org.knowledge_dir / "policy-successor.md").write_text(authoring._render_doc({
        **fields, "id": "policy-successor", "supersedes": "policy-example", "effective_from": effective,
    }, "Different guidance."), encoding="utf-8")
    assert capture(org)["status"] == status


def test_opposing_attached_instruction_is_flagged_in_review(org):
    install_attached_policy(org, "Never include a minimal reproduction.")
    proposal = capture(org, rule="Always include a minimal reproduction!")
    detail = review(org, proposal["id"])
    assert "feedback_review_revision" in detail
    conflicts = [w for w in detail["warnings"] if "may contradict" in w]
    assert len(conflicts) == 1
    assert any("tag" in w.lower() for w in detail["warnings"])
    assert "Never include" not in json.dumps(detail)


def test_stale_role_requires_new_preview_and_preserves_concurrent_edits(org):
    pid = capture(org)["id"]
    original = review(org, pid)
    path = org.knowledge_dir / "roles" / "role-reviewer.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nKeep this new guidance.\n", encoding="utf-8")
    before = live(org)
    with pytest.raises(ValueError, match="changed"):
        feedback_review.approve_feedback(org, receipt(original))
    assert live(org) == before
    refreshed = review(org, pid)
    assert refreshed["warnings"] and receipt(original) != receipt(refreshed)
    assert feedback_review.approve_feedback(org, receipt(refreshed))["ok"]
    assert "Keep this new guidance." in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("timing", ["after_preview", "during_pack_check"])
def test_approval_refuses_concurrent_changes_outside_diff_context(org, monkeypatch, timing):
    path = org.knowledge_dir / "roles" / "role-reviewer.md"
    path.write_bytes(path.read_bytes() + b"\n" + b"Synthetic detail.\n" * 8)
    pid = capture(org)["id"]
    detail = review(org, pid)
    before = live(org)
    original = path.read_bytes()
    if timing == "after_preview":
        get_proposal = authoring.get_proposal

        def edit_after_preview(*args, **kwargs):
            result = get_proposal(*args, **kwargs)
            if kwargs.get("include_preview"):
                path.write_bytes(original.removesuffix(b"Synthetic detail.\n") + b"Updated detail.\n")
            return result

        monkeypatch.setattr(authoring, "get_proposal", edit_after_preview)
    else:
        verify_pack_sizes = feedback_review._verify_pack_sizes

        def edit_during_pack_check(*args):
            verify_pack_sizes(*args)
            path.write_bytes(original.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

        monkeypatch.setattr(feedback_review, "_verify_pack_sizes", edit_during_pack_check)

    with pytest.raises(ValueError, match="changed"):
        feedback_review.approve_feedback(org, receipt(detail))
    edited = path.read_bytes()
    assert edited != original
    assert live(org) == {**before, "roles/role-reviewer.md": edited}
    refreshed = review(org, pid)
    assert refreshed["diffs"] == detail["diffs"]
    assert refreshed["feedback_review_revision"] != detail["feedback_review_revision"]
    assert refreshed["proposal"]["status"] == "staged"


def test_changed_artifact_and_extra_eval_block_approval(org):
    pid = capture(org)["id"]
    detail = review(org, pid)
    folder = org.knowledge_dir / "proposals" / pid
    (folder / "artifact.md").write_text(detail["artifact_markdown"] + "Another rule.", encoding="utf-8")
    assert "feedback_review_revision" not in review(org, pid)
    with pytest.raises(ValueError, match="changed"):
        feedback_review.approve_feedback(org, receipt(detail))
    (folder / "eval.yaml").write_text("cases: []", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid chat"):
        feedback_review.approve_feedback(org, receipt(detail))
    assert not (org.knowledge_dir / detail["proposal"]["target_relpath"]).exists()


def test_refuse_active_managed_run_and_roll_back_failed_role_write(org, monkeypatch):
    pid = capture(org)["id"]
    detail = review(org, pid)
    before = live(org)
    store = WorkflowStore(org.data_dir / STORE_FILENAME)
    run = {"status": "paused", "workflow_id": "managed",
           "spec": {"steps": [{"role_id": "role-reviewer"}]}}
    with store.transaction() as db:
        db.execute("INSERT INTO runs VALUES ('managed-run','default',?)", (json.dumps(run),))
    with pytest.raises(ValueError, match="managed run"):
        feedback_review.approve_feedback(org, receipt(detail))
    assert live(org) == before
    with store.transaction() as db:
        db.execute("UPDATE runs SET state=?", (json.dumps({**run, "status": "completed"}),))
    write = authoring._atomic_write_bytes

    def injected_failure(path, content):
        if path == org.knowledge_dir / "roles" / "role-reviewer.md":
            raise OSError("synthetic second write failure")
        write(path, content)

    monkeypatch.setattr(authoring, "_atomic_write_bytes", injected_failure)
    with pytest.raises(OSError, match="second write"):
        feedback_review.approve_feedback(org, receipt(detail))
    assert live(org) == before
    assert review(org, pid)["proposal"]["status"] == "staged"


def test_over_budget_rule_never_activates(org, monkeypatch):
    pid = capture(org)["id"]
    detail = review(org, pid)
    before = live(org)
    monkeypatch.setattr(feedback_review, "PACK_BYTES", 100)
    with pytest.raises(ValueError, match="budget"):
        feedback_review.approve_feedback(org, receipt(detail))
    assert live(org) == before


def test_metadata_can_be_changed_only_by_reviewing_a_new_revision(org):
    from pipeline.policy_metadata import edit_metadata
    from pipeline.team_maps import build_team_map
    from pipeline.live_catalog import project_knowledge

    state = {"session_id": "chat", "role_id": "role-coordinator", "workflow_id": "feature-delivery",
             "org_id": org.org_id, "team_id": None, "completed": False}
    proposed = {"title": "Check bugs", "tags": ["testing"], "description": "Keep a record."}
    pid = capture_feedback(org, state, {"request_id": "meta", "role": "Reviewer", "rule": RULE, **proposed})["id"]
    initial = review(org, pid)
    assert initial["feedback_metadata"] == proposed
    policy = initial["proposal"]["target_id"]
    with pytest.raises(ValueError):
        edit_metadata(org, {**receipt(initial), "injection_tags": ["testing"]})
    edited = edit_metadata(org, {**receipt(initial), "title": "Reproducible findings", "tags": ["testing", "bugs"]})
    assert edited["feedback_metadata"]["description"] == proposed["description"]
    assert not (org.knowledge_dir / (policy + ".md")).exists()
    with pytest.raises(ValueError):
        feedback_review.approve_feedback(org, receipt(initial))
    with pytest.raises(ValueError):
        edit_metadata(org, {**receipt(initial), "tags": []})
    feedback_review.approve_feedback(org, receipt(edited))
    assert policy not in instructions(org, "role-tester")
    assert policy in instructions(org, "role-reviewer")
    assert capture(org, "again")["status"] == "active"
    assert next(p for p in build_team_map(org.knowledge_dir)["policies"] if p["id"] == policy) == {
        "id": policy, "name": "Reproducible findings", "tags": ["testing", "bugs"],
        "description": proposed["description"], "summary": RULE,
    }
    row = next(p for p in project_knowledge(org.knowledge_dir) if p["id"] == policy)
    assert row["title"] == "Reproducible findings" and row["content"] == RULE
    assert row["description"] == proposed["description"]
    with pytest.raises(ValueError):
        edit_metadata(org, {**receipt(edited), "tags": []})


def test_owner_can_share_an_existing_rule_instead_of_publishing_a_duplicate(org):
    from pipeline.policy_metadata import edit_metadata

    first = review(org, capture(org)["id"])
    feedback_review.approve_feedback(org, receipt(first))
    key = first["proposal"]["target_id"]
    kdir = org.knowledge_dir
    archived = (kdir / "proposals" / first["proposal"]["id"] / "proposal.json").read_bytes()
    state = {"session_id": "chat", "role_id": "role-coordinator", "workflow_id": "feature-delivery",
             "org_id": org.org_id, "team_id": None, "completed": False}
    second = capture_feedback(org, state, {"request_id": "other", "role": "Tester", "rule": RULE})
    detail = review(org, second["id"])
    assert detail["shared_policy"]["id"] == key
    with pytest.raises(ValueError):
        edit_metadata(org, {**receipt(detail), "reuse_policy_id": "policy-secrets"})
    shared = edit_metadata(org, {**receipt(detail), "reuse_policy_id": key})["proposals"][0]
    assert review(org, second["id"])["proposal"]["status"] == "discarded"
    assert key not in instructions(org, "role-tester")
    staged = review(org, shared["id"])
    assert set(staged["diffs"]) == {"roles/role-tester.md"}
    authoring.promote_proposal(kdir, shared["id"], reviewed_policy_revision=staged["policy_review_revision"], org=org)
    assert len(list(kdir.glob("policy-feedback-*.md"))) == 1
    assert (kdir / "proposals" / first["proposal"]["id"] / "proposal.json").read_bytes() == archived
    for role in ("role-tester", "role-reviewer"):
        assert instructions(org, role).count(key) == 1


def test_bulk_stages_metadata_only_and_keeps_legacy_policy_eligibility(org):
    from pipeline.policy_metadata import edit_metadata

    first = review(org, capture(org)["id"])
    feedback_review.approve_feedback(org, receipt(first))
    key = first["proposal"]["target_id"]
    kdir = org.knowledge_dir
    install_attached_policy(org, "Keep the original rule.", tags=["testing"])
    original = live(org)
    assert "policy-example" in instructions(org, "role-tester")
    changes = [{"id": key, "title": "Review details", "tags": ["testing"]},
               {"id": "policy-example", "description": "Original", "tags": ["security"]}]
    for wrong in ([*changes, changes[0]], [*changes, {"id": "role-reviewer", "title": "Wrong kind"}],
                  [{"id": key, "tags": ["hi\nthere"]}], [{"id": key, "required_ids": ["policy-test"]}]):
        with pytest.raises((ValueError, FileNotFoundError)):
            edit_metadata(org, {"updates": wrong})
        assert not authoring.list_proposals(kdir, "staged")
    staged = edit_metadata(org, {"updates": changes})["proposals"]
    assert len(staged) == 2
    assert live(org) == original
    for proposal in staged:
        detail = review(org, proposal["id"])
        authoring.promote_proposal(kdir, proposal["id"], org=org,
                                   reviewed_policy_revision=detail["policy_review_revision"])
    assert key not in instructions(org, "role-tester")
    assert "policy-example" in instructions(org, "role-tester")
    assert "policy-example" not in instructions(org, "role-security-reviewer")
    for item in changes:
        path = item["id"] + ".md"
        def raw_body(data):
            newline = b"\r\n" if data.startswith(b"---\r\n") else b"\n"
            return data.split(newline + b"---" + newline, 1)[1]

        assert raw_body(original[path]) == raw_body(live(org)[path])
        fm, _ = authoring._parse_doc(live(org)[path].decode())
        assert all(fm[k] == v for k, v in item.items())


def test_legacy_chat_metadata_cannot_grant_optional_injection(org):
    from pipeline.role_injection_export import traces

    install_attached_policy(org, RULE, source="role-feedback", title="Testing", tags=["testing"])
    assert "policy-example" not in instructions(org, "role-tester")
    assert "policy-example" in instructions(org, "role-reviewer")
    row = next(t for t in traces(org.knowledge_dir) if t["id"] == "injector-policy-example-active-role-injection")
    assert row["passed"] and "role-tester" not in row["reason"]


def test_verifier_reserves_space_for_dispatch_pins(org):
    from pipeline.policy_injection import verify_policy

    kdir = org.knowledge_dir
    policy = "policy-test-integrity"
    # The reviewer requires test integrity but neither of the managed baseline pins.
    verify_policy(kdir, policy, ["role-reviewer"], org=org)
    (kdir / "policy-destructive-ops.md").write_text(
        "---\nid: policy-destructive-ops\ntype: policy\n---\n" + "X" * 32000
    )
    with pytest.raises(ValueError, match="pack byte budget"):
        verify_policy(kdir, policy, ["role-reviewer"], org=org)


def test_untitled_chat_rule_is_named_after_its_opening_words(org):
    metadata = authoring.get_proposal(org.knowledge_dir, capture(org)["id"])["feedback_metadata"]
    assert metadata["title"] and RULE.startswith(metadata["title"].rstrip("…"))


def test_title_only_edit_can_be_edited_again(org):
    from pipeline.policy_metadata import edit_metadata

    install_attached_policy(org, "Keep the original rule.", tags=["testing"])
    for title in ("First name", "Second name"):
        staged = edit_metadata(org, {"updates": [{"id": "policy-example", "title": title}]})["proposals"][0]
        detail = review(org, staged["id"])
        assert "&id" not in detail["artifact_markdown"]
        authoring.promote_proposal(org.knowledge_dir, staged["id"], org=org,
                                   reviewed_policy_revision=detail["policy_review_revision"])
    fm, _ = authoring._parse_doc(live(org)["policy-example.md"].decode())
    assert fm["title"] == "Second name" and fm["tags"] == fm["injection_tags"] == ["testing"]


def test_chat_rule_keeps_a_readable_title(org):
    long_rule = "確認" * 50
    assert feedback_review._default_title(long_rule) == long_rule[:79] + "…"

    staged = review(org, capture(org)["id"])
    original = staged["feedback_metadata"]["title"]
    edited = feedback_review.revise_metadata(
        org, staged["proposal"]["id"], staged["feedback_review_revision"], {"title": "", "tags": ["testing"]})
    assert edited["ok"]
    assert review(org, staged["proposal"]["id"])["feedback_metadata"]["title"] == original
