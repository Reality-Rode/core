from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import hashlib
from io import BytesIO
import json
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from pipeline import action_board, operator_store, workflow_access, workflow_approvals
from pipeline.org_context import resolve_org
from pipeline.workflow_approvals import WorkflowApprovalError, WorkflowApprovals
from pipeline.workflow_controller import provider_binding
from pipeline.workflow_store import read_run, write_effect, write_run


_ACTION = "queue-playtest"
_RUN = "completed-fixture"
_ARTIFACTS = {"artifact-a": "Synthetic alpha payload", "artifact-b": "Synthetic beta payload"}


def _digest(content):
    return "sha256:" + hashlib.sha256(content.encode()).hexdigest()


def _future():
    return (datetime.now(UTC) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")


class _Studio:
    def __init__(self, base, monkeypatch):
        self.profile = base / "profile"
        self.engine = base / "engine"
        self.project = base / "project"
        for path in (self.profile, self.engine, self.project):
            path.mkdir(mode=0o700)
        self.access = self.profile / "workflow-access.json"
        self.access.touch(mode=0o600)
        self.proof = "5b" * 32
        self.rollout = {"version": 1, "organizations": []}
        monkeypatch.setattr(workflow_access, "_profile_directory", lambda: self.profile)
        monkeypatch.setenv("RR_WORKFLOW_OPERATOR_TOKEN", self.proof)
        monkeypatch.setattr(workflow_approvals, "find_code_root", lambda: self.engine)
        self.add_org("studio")
        self.org = resolve_org(self.engine, "studio")
        self.approvals = WorkflowApprovals(self.org)

    def add_org(self, name):
        org = self.engine / "orgs" / name
        knowledge = org / "knowledge"
        knowledge.mkdir(parents=True)
        (org / "org.yaml").write_text(json.dumps({
            "id": name, "name": name, "target_repo": {"path": str(self.project)},
            "active_roles": ["role-first"], "default_workflow": "managed",
        }), encoding="utf-8")
        policy_root = Path(__file__).resolve().parents[3] / "shared" / "policies"
        for policy_id in ("policy-secrets", "policy-destructive-ops"):
            relative = Path(policy_id) / "1.0.0.md"
            shared = self.engine / "shared" / "policies" / relative
            shared.parent.mkdir(parents=True, exist_ok=True)
            content = (policy_root / relative).read_bytes()
            shared.write_bytes(content)
            (knowledge / f"{policy_id}.md").write_bytes(content)
        (knowledge / "role-first.md").write_text("---\nid: role-first\ntype: role\n---\nRole.\n", encoding="utf-8")
        spec = {
            "id": "managed", "type": "workflow", "schema_version": 2,
            "steps": [{"step_id": "first", "role_id": "role-first", "required_policy_ids": [],
                       "exclusive_paths": [], "output_contract": "report", "required_checks": ["artifact-nonempty"],
                       "attempt_limit": 2}],
            "budgets": {"max_corrective_retries_per_edge": 2, "max_rejection_events": 4, "max_transport_retries": 2},
            "completion": {"hook_id": "none", "require_all_steps_accepted": True},
        }
        workflows = knowledge / "workflows"
        workflows.mkdir()
        (workflows / "managed.md").write_text(f"---\n{json.dumps(spec)}\n---\nFixture.\n", encoding="utf-8")
        self.rollout["organizations"].append({
            "organization_id": name, "repository_id": str(self.project), "allow_mock": True,
            "enabled": True, "operator_token_sha256": _digest(self.proof).removeprefix("sha256:"),
            "expires_at": _future(),
        })
        self.save_rollout()

    def save_rollout(self):
        self.access.write_text(json.dumps(self.rollout), encoding="utf-8")

    def controller(self):
        return workflow_access.WorkflowAccess(self.org).controller()

    def complete(self, run_id=_RUN):
        controller = self.controller()
        run = controller.start(run_id, "Synthetic task payload", workflow_id="managed")
        assignment = controller.dispatch(run_id, expected_version=run["version"],
                                         provider=provider_binding("studio", "mock"))["assignment"]
        result = controller.record(
            run_id, assignment_id=assignment["assignment_id"], session_id=assignment["session_id"],
            result={
                "result_id": f"synthetic-output-{run_id}", "assignment_id": assignment["assignment_id"],
                "output_contract_version": "report", "artifacts": [
                    {"artifact_id": artifact_id, "immutable": True, "digest": _digest(content)}
                    for artifact_id, content in _ARTIFACTS.items()
                ],
            },
            artifacts=_ARTIFACTS,
        )
        assert result["status"] == "complete"
        return controller

    def request(self, operation, *, action=_ACTION, **fields):
        return self.approvals.execute({"op": operation, "action": action, **fields})

    def pending(self):
        for version, mode in enumerate(("observation", "assisted")):
            self.request("configure", expected_version=version, mode=mode, expires_at=_future(),
                         limit=5, reason="Synthetic review plan")
        receipt = self.request("propose", expected_version=2, run_id=_RUN)
        assert receipt["status"] == "pending"
        return receipt


@pytest.fixture
def studio(tmp_path, monkeypatch):
    return _Studio(tmp_path, monkeypatch)


def test_an_unlabeled_operator_token_cannot_enter_audit_history(studio):
    with pytest.raises(WorkflowApprovalError) as refusal:
        studio.request("configure", expected_version=0, mode="observation", expires_at=_future(),
                       limit=1, reason="operator " + studio.proof)
    assert studio.proof not in str(refusal.value)
    assert studio.request("history") == {"events": []}


@pytest.mark.parametrize("attributed", [False, True])
def test_accepted_artifacts_bind_private_inbox_across_restart(studio, attributed):
    if attributed:
        path = studio.org.org_root / "org.yaml"
        manifest = json.loads(path.read_bytes())
        manifest["teams"] = [{"id": "delivery", "name": "Delivery", "role_ids": ["role-first"],
                              "workflow_ids": ["managed"]}]
        path.write_text(json.dumps(manifest), encoding="utf-8")
        studio.org = resolve_org(studio.engine, "studio")
        studio.approvals = WorkflowApprovals(studio.org)
    run = studio.complete().inspect(_RUN)
    assert run["team_id"] == ("delivery" if attributed else None)
    pending = studio.pending()
    subject = pending["subject"]
    assert subject == {
        "run_id": _RUN, "workflow_id": "managed", "revision": run["revision"],
        "snapshot_digest": run["snapshot_digest"], "manifest_digest": subject["manifest_digest"],
        "artifacts": sorted(map(_digest, _ARTIFACTS.values())),
    }
    assert subject["manifest_digest"].startswith("sha256:") and len(subject["manifest_digest"]) == 71
    assert studio.request("inbox") == {"items": []}
    request_id = pending["request_id"]
    studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    studio.approvals = WorkflowApprovals(studio.org)
    assert studio.request("inbox") == {"items": []}
    assert studio.request("deliver", expected_version=2, request_id=request_id)["status"] == "delivered"
    item, = studio.request("inbox")["items"]
    assert item["subject"] == subject
    assert item["request_id"] == request_id
    ledger, = (studio.profile / "action-approvals").glob("*/ledger.json")
    persisted = ledger.read_text(encoding="utf-8")
    for private in (*_ARTIFACTS, *_ARTIFACTS.values(), "Synthetic task payload", studio.proof):
        assert private not in persisted
    assert not (studio.profile / "creative-memory").exists()
    studio.add_org("another-studio")
    other = WorkflowApprovals(resolve_org(studio.engine, "another-studio"))
    assert other.execute({"op": "inbox", "action": _ACTION}) == {"items": []}


@pytest.mark.parametrize("drift", ["revision", "missing-artifact", "wrong-bytes", "unresolved", "revoked", "swap", "policy"])
def test_current_run_evidence_is_rechecked_for_delivery(studio, drift):
    controller = studio.complete()
    request_id = studio.pending()["request_id"]
    studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    with controller.store.transaction() as db:
        run = read_run(db, _RUN)
        if drift == "revision":
            run["revision"] += 1
        elif drift == "missing-artifact":
            db.execute("DELETE FROM broker_artifacts WHERE digest = ?", (_digest(_ARTIFACTS["artifact-a"]),))
        elif drift == "wrong-bytes":
            db.execute("UPDATE broker_artifacts SET content = ? WHERE digest = ?",
                       (b"Synthetic changed bytes", _digest(_ARTIFACTS["artifact-a"])))
        elif drift == "unresolved":
            effect, = controller.store.list_outbox(_RUN)
            effect["status"] = "uncertain"
            write_effect(db, effect)
        elif drift == "revoked":
            run["revoked"] = True
        elif drift == "swap":
            for submission in (*run["accepted"]["first"].values(), *run["submissions"].values()):
                artifacts = submission["artifacts"]
                artifacts[0]["digest"], artifacts[1]["digest"] = artifacts[1]["digest"], artifacts[0]["digest"]
            by_id = run["artifact_digests"]
            by_id["artifact-a"], by_id["artifact-b"] = by_id["artifact-b"], by_id["artifact-a"]
        elif drift == "policy":
            with (studio.org.knowledge_dir / "workflows" / "managed.md").open("a", encoding="utf-8") as document:
                document.write("\nChanged workflow fixture.\n")
        write_run(db, run)
    with pytest.raises(WorkflowApprovalError):
        studio.request("deliver", expected_version=2, request_id=request_id)
    assert studio.request("inbox") == {"items": []}
    studio.request("revoke", expected_version=2, request_id=request_id, reason="Revoke obsolete approval")


def test_approval_requires_current_artifact_bytes(studio):
    controller = studio.complete()
    request_id = studio.pending()["request_id"]
    with controller.store.transaction() as db:
        db.execute("DELETE FROM broker_artifacts")
    with pytest.raises(WorkflowApprovalError):
        studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    assert studio.request("inspect", request_id=request_id)["status"] == "pending"
    studio.request("deny", expected_version=2, request_id=request_id, reason="Evidence is missing")


def test_concurrent_delivery_retries_record_one_item_and_debit(studio):
    studio.complete()
    request_id = studio.pending()["request_id"]
    studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    barrier = Barrier(3)

    def deliver():
        approvals = WorkflowApprovals(studio.org)
        barrier.wait(timeout=10)
        return approvals.execute({
            "op": "deliver", "action": _ACTION, "expected_version": 2, "request_id": request_id,
        })

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(deliver) for _ in range(3)]
        receipts = [future.result() for future in futures]
    assert receipts[0]["status"] == "delivered"
    assert receipts == [receipts[0]] * 3
    item, = studio.request("inbox")["items"]
    assert item["request_id"] == request_id
    assert studio.request("status")["remaining"] == 4


@pytest.mark.parametrize("change", ["expiry", "policy"])
def test_publication_refuses_change_during_staging(studio, monkeypatch, change):
    studio.complete()
    request_id = studio.pending()["request_id"]
    studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    expires = datetime.fromisoformat(studio.request("status")["expires_at"])
    save = workflow_approvals._save

    def drift_during_save(path, staged, scope, state, *, before_publish):
        def changed_scope():
            assert staged.is_file()
            if change == "expiry":
                monkeypatch.setattr(workflow_approvals, "datetime", SimpleNamespace(
                    now=lambda tz: expires.astimezone(tz), fromisoformat=datetime.fromisoformat,
                ))
            else:
                source = studio.org.knowledge_dir / "workflows" / "managed.md"
                with source.open("a", encoding="utf-8") as document:
                    document.write("\nChanged workflow fixture.\n")
            before_publish()

        return save(path, staged, scope, state, before_publish=changed_scope)

    monkeypatch.setattr(workflow_approvals, "_save", drift_during_save)
    with pytest.raises(WorkflowApprovalError):
        studio.request("deliver", expected_version=2, request_id=request_id)
    assert studio.request("inbox") == {"items": []}
    assert not list((studio.profile / "action-approvals").glob("*/ledger.pending"))


def test_reauthorize_before_publication(studio, monkeypatch):
    studio.complete()
    request_id = studio.pending()["request_id"]
    studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    apply = workflow_approvals.action_board.apply

    def disable_after_delivery(state, request, subject, now, **kwargs):
        result = apply(state, request, subject, now, **kwargs)
        if request["op"] == "deliver":
            studio.rollout["organizations"][0]["enabled"] = False
            studio.save_rollout()
        return result

    monkeypatch.setattr(workflow_approvals.action_board, "apply", disable_after_delivery)
    with pytest.raises(WorkflowApprovalError, match="authorized operator"):
        studio.request("deliver", expected_version=2, request_id=request_id)
    studio.rollout["organizations"][0]["enabled"] = True
    studio.save_rollout()
    assert studio.request("inbox") == {"items": []}


def test_cli_authenticates_before_read_and_refuses_duplicate_or_oversized_json(studio, monkeypatch, capsys):
    arguments = ["--org", "studio", "--request-json", "-"]

    class Unreadable:
        def read(self, size):
            pytest.fail("Request input read before authorization")

    monkeypatch.setattr(workflow_approvals.sys, "stdin", SimpleNamespace(buffer=Unreadable()))
    with monkeypatch.context() as unauthorized:
        unauthorized.delenv("RR_WORKFLOW_OPERATOR_TOKEN")
        assert workflow_approvals.main(arguments) == 1
    assert "authorized operator" in capsys.readouterr().err
    for raw in (
        b'{"op":"status","op":"synthetic private argument","action":"queue-playtest"}',
        b' ' * workflow_approvals._REQUEST_LIMIT + b'{}',
        b'{"op":"status","action":"queue-playtest","unexpected":NaN}',
    ):
        monkeypatch.setattr(workflow_approvals.sys, "stdin", SimpleNamespace(buffer=BytesIO(raw)))
        assert workflow_approvals.main(arguments) == 1
        assert "synthetic private argument" not in capsys.readouterr().err
    request = BytesIO(b'{"op":"status","action":"queue-playtest"}')
    monkeypatch.setattr(workflow_approvals.sys, "stdin", SimpleNamespace(buffer=request))
    assert workflow_approvals.main(arguments) == 0
    assert json.loads(capsys.readouterr().out)["version"] == 0


class _Sink:
    """Stand in for a review tool: perform one effect for each new inbox item, in either queue."""

    def __init__(self, studio):
        self.studio = studio
        self.effects = {}

    def run(self):
        for action in action_board.ACTIONS:
            for item in self.studio.request("inbox", action=action)["items"]:
                self.effects.setdefault((action, item["item_id"]), item["subject"]["run_id"])
        return sorted((action, run_id) for (action, _), run_id in self.effects.items())


def _advance(studio, mode, action=_ACTION, limit=1):
    modes = action_board.MODES[1:action_board.MODES.index(mode) + 1]
    for version, step in enumerate(modes):
        fields = {"workflow_id": "managed"} if step == "conditional" else {}
        studio.request("configure", action=action, expected_version=version, mode=step, expires_at=_future(),
                       limit=limit, reason="Synthetic review plan", **fields)
    return len(modes)


@pytest.mark.parametrize("case", [
    "unapproved", "denied", "revoked", "revised", "expired", "paused", "restored", "mode-changed", "other-queue",
])
def test_refused_requests_have_zero_effects(studio, monkeypatch, case):
    controller, sink = studio.complete(), _Sink(studio)
    _advance(studio, "assisted", "queue-art-review")
    request_id = studio.pending()["request_id"]
    version, action = 2, _ACTION
    if case == "denied":
        studio.request("deny", expected_version=2, request_id=request_id, reason="Synthetic denial")
    elif case != "unapproved":
        studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    if case == "revoked":
        studio.request("revoke", expected_version=2, request_id=request_id, reason="Synthetic withdrawal")
    elif case == "revised":
        with controller.store.transaction() as db:
            run = read_run(db, _RUN)
            run["revision"] += 1
            write_run(db, run)
    elif case == "expired":
        expires = datetime.fromisoformat(studio.request("status")["expires_at"])
        monkeypatch.setattr(workflow_approvals, "datetime", SimpleNamespace(
            now=lambda tz: expires.astimezone(tz), fromisoformat=datetime.fromisoformat,
        ))
    elif case in {"paused", "restored"}:
        version = studio.request("pause", expected_version=2, reason="Synthetic stop")["version"]
        if case == "restored":
            version = studio.request("restore", expected_version=version, target_version=2,
                                     reason="Synthetic recovery")["version"]
    elif case == "mode-changed":
        version = studio.request("configure", expected_version=2, mode="conditional", workflow_id="managed",
                                 expires_at=_future(), limit=5, reason="Synthetic promotion")["version"]
    elif case == "other-queue":
        action = "queue-art-review"
    remaining = studio.request("status")["remaining"]
    # The current version proves that each case is refused for its own reason. The old one is a replay.
    for expected_version in {2, version}:
        with pytest.raises(WorkflowApprovalError):
            studio.request("deliver", action=action, expected_version=expected_version, request_id=request_id)
    assert sink.run() == []
    assert studio.request("status")["remaining"] == remaining


@pytest.mark.parametrize("published", [False, True], ids=["before-save", "after-save"])
def test_interrupted_delivery_has_one_effect_after_retry(studio, monkeypatch, published):
    studio.complete()
    sink = _Sink(studio)
    request_id = studio.pending()["request_id"]
    studio.request("approve", expected_version=2, request_id=request_id, reason="Synthetic approval")
    replace = operator_store._replace

    def interrupt(staged, path):
        if published:
            replace(staged, path)
        raise KeyboardInterrupt

    with monkeypatch.context() as interrupted:
        interrupted.setattr(operator_store, "_replace", interrupt)
        with pytest.raises(KeyboardInterrupt):
            studio.request("deliver", expected_version=2, request_id=request_id)
    assert sink.run() == ([(_ACTION, _RUN)] if published else [])
    receipts = [studio.request("deliver", expected_version=2, request_id=request_id) for _ in range(2)]
    assert receipts[0] == receipts[1] and receipts[0]["status"] == "delivered"
    assert sink.run() == [(_ACTION, _RUN)]
    assert studio.request("status")["remaining"] == 4
    with pytest.raises(WorkflowApprovalError):
        studio.request("propose", expected_version=2, run_id=_RUN)


def test_exhausted_queue_returns_to_manual_review_without_affecting_the_other(studio):
    for run_id in (_RUN, "second-run", "third-run"):
        studio.complete(run_id)
    sink, art = _Sink(studio), "queue-art-review"
    version = _advance(studio, "bounded")
    _advance(studio, "bounded", art)
    queued = [studio.request("propose", expected_version=version, run_id=run_id) for run_id in (_RUN, "second-run")]
    assert [request["status"] for request in queued] == ["authorized", "authorized"]
    studio.request("deliver", expected_version=version, request_id=queued[0]["request_id"])
    with pytest.raises(WorkflowApprovalError):
        studio.request("deliver", expected_version=version, request_id=queued[1]["request_id"])
    with pytest.raises(WorkflowApprovalError):
        studio.request("propose", expected_version=version, run_id="third-run")
    # An exhausted queue refuses work. Manual review resumes only when the operator chooses it.
    assert studio.request("status")["mode"] == "bounded"
    studio.request("pause", expected_version=version, reason="Return to manual review")
    manual = studio.request("restore", expected_version=version + 1, target_version=2, reason="Return to manual review")
    assert (manual["mode"], manual["remaining"]) == ("assisted", 1)

    other = studio.request("status", action=art)
    assert (other["mode"], other["remaining"], other["paused"]) == ("bounded", 1, False)
    request = studio.request("propose", action=art, expected_version=version, run_id=_RUN)
    studio.request("deliver", action=art, expected_version=version, request_id=request["request_id"])

    third = studio.request("propose", expected_version=manual["version"], run_id="third-run")
    assert third["status"] == "pending"
    with pytest.raises(WorkflowApprovalError):
        studio.request("deliver", expected_version=manual["version"], request_id=third["request_id"])
    with pytest.raises(WorkflowApprovalError):
        studio.request("configure", expected_version=manual["version"], mode="bounded", expires_at=_future(),
                       limit=1, reason="Skip a level")
    assert sink.run() == [(art, _RUN), (_ACTION, _RUN)]
    decision = {"expected_version": manual["version"], "request_id": third["request_id"]}
    studio.request("approve", reason="Synthetic approval", **decision)
    studio.request("deliver", **decision)
    assert sink.run() == [(art, _RUN), (_ACTION, _RUN), (_ACTION, "third-run")]
