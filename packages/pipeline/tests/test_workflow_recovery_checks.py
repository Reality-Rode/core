from __future__ import annotations

import json

from pipeline import export_ui, workflow_recovery, workflow_recovery_checks
from pipeline.org_context import resolve_org
from pipeline.schema import EvalRow


def test_cli_runs_deterministic_controls(capsys):
    assert workflow_recovery_checks.main([]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows == workflow_recovery_checks.controls()
    assert {row["task_id"] for row in rows} == {
        "workflow-recovery-pending-restart",
        "workflow-recovery-undelivered-retry",
        "workflow-recovery-committed-restart",
        "workflow-recovery-rework-restart",
        "workflow-recovery-crash-before-commit",
        "workflow-recovery-crash-after-commit",
        "workflow-recovery-conflicting-delivery",
        "workflow-recovery-unknown-delivery",
    }
    for row in rows:
        assert EvalRow.model_validate(row).passed is True


def test_controls_fail_when_claimed_effect_is_reported_as_repeatable(monkeypatch, capsys):
    original = workflow_recovery.recovery_plan

    def expose_claimed_effect_for_retry(*args, **kwargs):
        plan = original(*args, **kwargs)
        for action in plan["next_actions"]:
            if action["action"] == "reconcile":
                action["action"] = "retry-dispatch"
        return plan

    monkeypatch.setattr(workflow_recovery, "recovery_plan", expose_claimed_effect_for_retry)
    assert workflow_recovery_checks.main([]) == 1
    rows = json.loads(capsys.readouterr().out)
    assert {row["task_id"] for row in rows if not row["passed"]} == {
        "workflow-recovery-undelivered-retry", "workflow-recovery-committed-restart",
        "workflow-recovery-unknown-delivery",
    }
    assert all(row["score"] == 0 and row["faults"] for row in rows if not row["passed"])


def test_recovery_evals_export_only_to_default_organization_without_overrides(tmp_path, monkeypatch):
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
    original = workflow_recovery_checks.controls

    def capture_controls():
        rows = original()
        calls.append(rows)
        return rows

    monkeypatch.setattr(workflow_recovery_checks, "controls", capture_controls)
    for scope, org, overrides in (
        ("default", default, {}),
        ("data-override", default, {"data_dir": override}),
        ("knowledge-override", default, {"knowledge_dir": override}),
        ("named", named, {}),
    ):
        dest = tmp_path / scope
        export_ui.export_ui(dest, org=org, **overrides)
        rows = json.loads((dest / "evals.json").read_text(encoding="utf-8"))
        actual = [row for row in rows if row["agent_id"] == "workflow-recovery"]
        assert all(row["source"] == "recovery" for row in actual)
        added_fields = {"source", "display_title", "purpose", "expected_text", "observed_text"}
        legacy = [{key: value for key, value in row.items() if key not in added_fields} for row in actual]
        assert legacy == (calls[0] if scope == "default" else [])
        for name in ("agents.json", "metrics.json"):
            assert "workflow-recovery" not in (dest / name).read_text(encoding="utf-8")
    assert len(calls) == 1
    assert len(calls[0]) == 8 and all(row["passed"] for row in calls[0])
