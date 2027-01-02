from __future__ import annotations

import json
from datetime import timedelta

import pytest

from pipeline import action_board, action_checks, export_ui
from pipeline.org_context import resolve_org
from pipeline.schema import EvalRow


def test_cli_runs_deterministic_offline_controls(capsys):
    assert action_checks.main([]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == action_checks.controls()
    assert {row["task_id"] for row in rows} == {
        "action-approval-subject-binding",
        "action-approval-revoke-queued",
        "action-approval-pause-restore",
        "action-approval-automatic-limits",
        "action-approval-expiry",
    }
    assert all(EvalRow.model_validate(row).passed for row in rows)


def test_control_fails_when_successful_delivery_is_mutated_to_noop(monkeypatch, capsys):
    original = action_board.apply

    def hide_delivery(state, request, subject, now):
        if request.get("op") == "deliver" and request.get("action") == "queue-art-review":
            return {"status": "delivered"}
        return original(state, request, subject, now)

    monkeypatch.setattr(action_board, "apply", hide_delivery)
    assert action_checks.main([]) == 1
    rows = json.loads(capsys.readouterr().out)
    assert {row["task_id"] for row in rows if not row["passed"]} == {"action-approval-automatic-limits"}
    assert all(row["score"] == 0 and row["faults"] for row in rows if not row["passed"])


def test_controls_detect_stale_evidence_and_spent_budget_at_delivery(monkeypatch):
    original = action_board.apply

    def bypass_final_check(state, request, subject, now):
        if request["op"] == "deliver":
            if subject["run_id"] == "synthetic-run-second":
                return {"status": "delivered"}
            if subject["revision"] != action_checks._SUBJECT["revision"]:
                subject = dict(action_checks._SUBJECT)
        return original(state, request, subject, now)

    monkeypatch.setattr(action_board, "apply", bypass_final_check)
    failures = {row["task_id"] for row in action_checks.controls() if not row["passed"]}
    assert failures == {"action-approval-subject-binding", "action-approval-automatic-limits"}


@pytest.mark.parametrize("fault", ["approve", "deliver", "inbox", "quota", "journal"])
def test_expiry_control_detects_acceptance_or_side_effects(monkeypatch, fault):
    original = action_board.apply
    expiry = action_checks._NOW + timedelta(hours=1)
    refused = False

    def broken_boundary(state, request, subject, now):
        nonlocal refused
        op = request["op"]
        if now == expiry and op in ("approve", "deliver") and op == fault:
            return original(state, request, subject, now - timedelta(seconds=1))
        try:
            result = original(state, request, subject, now)
        except ValueError:
            if now == expiry and op == "deliver":
                refused = True
                if fault == "journal":
                    state["unexpected"] = True
            raise
        if refused and op == "inbox" and fault == "inbox":
            result["items"].append({"run_id": "unexpected"})
        if refused and op == "status" and fault == "quota":
            result["remaining"] -= 1
        return result

    monkeypatch.setattr(action_board, "apply", broken_boundary)
    failed, = (row for row in action_checks.controls() if not row["passed"])
    assert failed["task_id"] == "action-approval-expiry"
    assert fault in failed["faults"][0]


def test_expiry_control_requires_a_real_delivery_before_the_deadline(monkeypatch):
    original = action_board.apply

    def report_success_only(state, request, subject, now):
        if request["op"] == "deliver" and now == action_checks._NOW + timedelta(hours=1, seconds=-1):
            return {"status": "delivered"}
        return original(state, request, subject, now)

    monkeypatch.setattr(action_board, "apply", report_success_only)
    failed, = (row for row in action_checks.controls() if not row["passed"])
    assert failed["task_id"] == "action-approval-expiry"
    assert "inbox" in failed["faults"][0]


def test_action_approval_evals_export_only_to_default_without_overrides(tmp_path, monkeypatch):
    repo = tmp_path / "engine"
    (repo / "knowledge").mkdir(parents=True)
    named_root = repo / "orgs" / "named"
    (named_root / "knowledge").mkdir(parents=True)
    (named_root / "org.yaml").write_text("id: named\nname: Named\n", encoding="utf-8")
    default = resolve_org(repo)
    named = resolve_org(repo, "named")
    override = tmp_path / "override"
    override.mkdir()
    calls = []
    original = action_checks.controls

    def capture_controls():
        rows = original()
        calls.append(rows)
        return rows

    monkeypatch.setattr(action_checks, "controls", capture_controls)
    for scope, org, overrides in (
        ("default", default, {}),
        ("data-override", default, {"data_dir": override}),
        ("knowledge-override", default, {"knowledge_dir": override}),
        ("named", named, {}),
    ):
        dest = tmp_path / scope
        export_ui.export_ui(dest, org=org, **overrides)
        rows = json.loads((dest / "evals.json").read_text(encoding="utf-8"))
        actual = [row for row in rows if row["agent_id"] == "action-approvals"]
        assert all(row["source"] == "approval" for row in actual)
        if scope == "default":
            expiry, = (row for row in actual if row["task_id"] == "action-approval-expiry")
            assert expiry["display_title"] == "Approval expiry"
            assert "quota" in expiry["purpose"]
        added_fields = {"source", "display_title", "purpose", "expected_text", "observed_text"}
        legacy = [{key: value for key, value in row.items() if key not in added_fields} for row in actual]
        assert legacy == (calls[0] if scope == "default" else [])
        for filename in ("agents.json", "metrics.json"):
            assert "action-approvals" not in (dest / filename).read_text(encoding="utf-8")
    assert len(calls) == 1
    assert len(calls[0]) == 5 and all(row["passed"] for row in calls[0])
