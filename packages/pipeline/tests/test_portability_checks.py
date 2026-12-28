import json
from dataclasses import replace

from pipeline import portability_checks as suite
from pipeline.portability_adapters import ADAPTERS, PortabilityAdapter
from pipeline.schema import EvalRow


def test_both_workflows_have_repeatable_public_results(capsys):
    assert suite.main([]) == 0
    raw = capsys.readouterr().out
    rows = json.loads(raw)
    assert rows == suite.controls()
    assert [row["task_id"] for row in rows] == [
        "portability-scene-delivery", "portability-appointment-delivery",
        "portability-scope", "portability-revocation", "portability-recovery", "portability-evidence",
    ]
    for row in rows:
        assert EvalRow.model_validate(row).passed and row["score"] == 1 and not row["faults"]
    assert "paper-observatory" not in raw and "imaginary-tuneup" not in raw


def test_receiver_noop_is_not_a_success_even_with_completed_work_and_approval(monkeypatch, capsys):
    commit = PortabilityAdapter.commit

    def skip_scene(self, *args):
        if self is not ADAPTERS["scene"]:
            commit(self, *args)

    monkeypatch.setattr(PortabilityAdapter, "commit", skip_scene)
    assert suite.main([]) == 1
    rows = json.loads(capsys.readouterr().out)
    assert not rows[0]["passed"] and rows[1]["passed"]
    assert not rows[4]["passed"]


def test_bad_domain_transform_cannot_define_its_own_expected_result(tmp_path):
    wrong = replace(ADAPTERS["scene"], _domain_effect=lambda _: {
        "room": "paper-observatory", "checkpoint_tiles": [[0, 0]],
    })
    wrong.commit(tmp_path, "operation", 1, wrong.candidate)
    assert wrong.count(tmp_path) == 1
    assert wrong.observe(tmp_path, "operation", 1, wrong.candidate) is False


def test_external_errors_are_never_disclosed_or_credited(monkeypatch, capsys):
    def crash(*args):
        raise OSError("private-fixture-contents")

    monkeypatch.setattr(suite, "_controller", crash)
    assert suite.main([]) == 1
    raw = capsys.readouterr().out
    assert "private-fixture-contents" not in raw
    assert all(not row["passed"] and row["score"] == 0 and row["faults"] for row in json.loads(raw))


def test_revoked_decision_regression_blocks_receiver(monkeypatch):
    original = suite.portability_approval.apply

    def lose_revocation(state, request, subject, now, *, scope_digest):
        if request["op"] == "revoke":
            return {"status": "revoked"}
        return original(state, request, subject, now, scope_digest=scope_digest)

    commits = []
    monkeypatch.setattr(suite.portability_approval, "apply", lose_revocation)
    monkeypatch.setattr(PortabilityAdapter, "commit", lambda *args: commits.append(True))
    rows = suite.controls()
    assert not next(row for row in rows if row["task_id"] == "portability-revocation")["passed"]
    assert not commits


def test_receiver_failure_cannot_pass_incomplete_scope_probe(monkeypatch):
    def crash(*args):
        raise OSError("receiver offline")

    monkeypatch.setattr(PortabilityAdapter, "commit", crash)
    assert not next(row for row in suite.controls() if row["task_id"] == "portability-scope")["passed"]


def test_advertised_permissions_must_be_enforced(monkeypatch):
    monkeypatch.setattr(suite.WorkflowController, "reject", lambda *args, **kwargs: {})
    assert not any(row["passed"] for row in suite.controls())


def test_current_but_incorrect_effect_cannot_pass_evidence(monkeypatch):
    observe = PortabilityAdapter.observe

    def trust_corrupt_copy(self, root, *args):
        return True if root.name == "corrupt" else observe(self, root, *args)

    monkeypatch.setattr(PortabilityAdapter, "observe", trust_corrupt_copy)
    assert not next(row for row in suite.controls() if row["task_id"] == "portability-evidence")["passed"]
