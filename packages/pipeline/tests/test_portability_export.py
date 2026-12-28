import json

from pipeline import export_ui, portability_checks
from pipeline.org_context import resolve_org
from pipeline.dashboard_records import display_metadata


def test_portability_controls_have_safe_synthetic_dashboard_labels():
    expected = {
        "portability-scene-delivery": "Placing a game checkpoint",
        "portability-appointment-delivery": "Reserving an appointment",
        "portability-scope": "Keeping projects separate",
        "portability-revocation": "Stopping revoked work",
        "portability-recovery": "Recovering interrupted delivery",
        "portability-evidence": "Checking independent evidence",
    }

    for task_id, title in expected.items():
        metadata = display_metadata(
            "portability",
            {"task_id": task_id, "passed": True, "private_context": "must not be copied"},
            org_id="default",
        )
        assert metadata["display_title"] == title
        assert metadata["purpose"]
        assert metadata["observed_text"] == "The check passed."
        assert "private_context" not in metadata


def test_default_export_keeps_portability_out_of_live_metrics_and_other_organizations(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "knowledge").mkdir(parents=True)
    named = root / "orgs" / "other"
    (named / "knowledge").mkdir(parents=True)
    (named / "org.yaml").write_text("id: other\nname: Other\n", encoding="utf-8")
    default = resolve_org(root)
    override = tmp_path / "other-data"
    override.mkdir()
    calls = []
    original = portability_checks.controls

    def capture():
        calls.append(original())
        return calls[-1]

    monkeypatch.setattr(portability_checks, "controls", capture)
    for label, org, args in (
        ("default", default, {}),
        ("named", resolve_org(root, "other"), {}),
        ("override", default, {"data_dir": override}),
        ("custom", default, {"knowledge_dir": override}),
    ):
        dest = tmp_path / label
        export_ui.export_ui(dest, org=org, **args)
        rows = json.loads((dest / "evals.json").read_text(encoding="utf-8"))
        controls = [row for row in rows if row["source"] == "portability"]
        assert len(controls) == (6 if label == "default" else 0)
        assert all(row["passed"] and row["display_title"] for row in controls)
        for filename in ("agents.json", "metrics.json"):
            assert "portability" not in (dest / filename).read_text(encoding="utf-8")
    assert len(calls) == 1
