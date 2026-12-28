import json
from dataclasses import replace

import pytest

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


PROJECT_DIGEST = "a" * 64
PROJECT_VERDICTS = {"delivery": True, "scope": True, "revocation": True, "recovery": True, "evidence": True}


def project_adapter(domain):
    def effect(payload):
        return {"accepted": ["external-fixture"]} if payload == {"label": "external-fixture"} else None

    return replace(
        ADAPTERS["scene"], candidate='{"label":"external-fixture"}', invalid='{"label":"wrong-fixture"}',
        _name=domain, _effect_items="accepted", _expected_effect='{"accepted":["external-fixture"]}',
        _domain_effect=effect,
    )


@pytest.mark.parametrize("domain", ("scene", "non-code"))
def test_external_projects_share_controls_without_modifying_builtin_adapters(domain, monkeypatch, capsys):
    adapter = project_adapter(domain)
    old_adapters = dict(ADAPTERS)
    controller = suite._controller
    authorize = suite._authorize
    organizations = []
    approval_scopes = []

    def observe_controller(root, organization, passed_adapter):
        assert passed_adapter is adapter
        organizations.append((organization, root))
        return controller(root, organization, passed_adapter)

    def observe_approval(action, subject, scope, checks):
        approval_scopes.append(scope)
        return authorize(action, subject, scope, checks)

    monkeypatch.setattr(suite, "_controller", observe_controller)
    monkeypatch.setattr(suite, "_authorize", observe_approval)
    assert suite.exercise_project(domain, adapter, PROJECT_DIGEST) == PROJECT_VERDICTS
    assert suite.exercise_project(domain, adapter, "0" * 64) == PROJECT_VERDICTS
    assert len(organizations) == 4
    assert organizations[0][0] == f"{domain}-{PROJECT_DIGEST}"
    assert organizations[2][0] == f"{domain}-" + "0" * 64
    assert approval_scopes == [suite.digest([organization, str(root)]) for organization, root in organizations[::2]]
    assert all(not root.exists() for _, root in organizations)
    assert dict(ADAPTERS) == old_adapters
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("domain, project_digest", [
    ("appointment", PROJECT_DIGEST), ("scene", "A" * 64), ("scene", "a" * 63),
    ("scene", PROJECT_DIGEST + "\n"), ("non-code", None),
])
def test_invalid_project_scope_fails_before_creating_a_workflow(domain, project_digest, monkeypatch):
    attempts = []
    monkeypatch.setattr(suite, "_exercise", lambda *args, **kwargs: attempts.append(True))
    result = suite.exercise_project(domain, project_adapter(domain), project_digest)
    assert result == dict.fromkeys(PROJECT_VERDICTS, False)
    assert not attempts


@pytest.mark.parametrize("crash", (True, False))
def test_incomplete_project_probe_fails_closed_without_disclosure(crash, monkeypatch, capsys):
    def incomplete(root, action, checks, **kwargs):
        checks["delivery"] = True
        if crash:
            raise ValueError("private project information")

    monkeypatch.setattr(suite, "_exercise", incomplete)
    result = suite.exercise_project("non-code", project_adapter("non-code"), PROJECT_DIGEST)
    assert result == dict.fromkeys(PROJECT_VERDICTS, False)
    assert capsys.readouterr() == ("", "")


def test_project_scope_requires_the_other_receiver_to_refuse_readback(monkeypatch):
    readback = PortabilityAdapter.observe

    def allow_cross_readback(self, *args):
        return True if self is ADAPTERS["scene"] else readback(self, *args)

    monkeypatch.setattr(PortabilityAdapter, "observe", allow_cross_readback)
    result = suite.exercise_project("non-code", project_adapter("non-code"), PROJECT_DIGEST)
    assert result == {**PROJECT_VERDICTS, "scope": False}


def test_project_probe_distinguishes_scope_refusal_from_unrelated_failure(monkeypatch):
    original = suite.recovery_plan

    def break_wrong_organization(store, *, run_id, organization_id, repository_id):
        if organization_id == "non-code-" + "0" * 64:
            raise ValueError("unrelated store error")
        return original(store, run_id=run_id, organization_id=organization_id, repository_id=repository_id)

    monkeypatch.setattr(suite, "recovery_plan", break_wrong_organization)
    result = suite.exercise_project("non-code", project_adapter("non-code"), PROJECT_DIGEST)
    assert result == dict.fromkeys(PROJECT_VERDICTS, False)


def test_identical_effect_from_different_snapshot_cannot_pass_scope(monkeypatch):
    readback = PortabilityAdapter.observe

    def allow_same_domain(self, *args):
        if self._name == "scene-" + "0" * 64:
            return True
        return readback(self, *args)

    monkeypatch.setattr(PortabilityAdapter, "observe", allow_same_domain)
    result = suite.exercise_project("scene", project_adapter("scene"), PROJECT_DIGEST)
    assert result == {**PROJECT_VERDICTS, "scope": False}
