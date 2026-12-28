import json

from pipeline import export_ui, independent_trials
from pipeline.dashboard_records import display_metadata
from pipeline.org_context import resolve_org


def test_trial_controls_have_synthetic_only_labels():
    expected = {
        "trial-binding": "Trial evidence binding",
        "trial-independence": "Trial independence screening",
    }
    for task_id, title in expected.items():
        metadata = display_metadata("trials", {"task_id": task_id, "passed": True}, org_id="default")
        assert metadata["display_title"] == title
        assert "synthetic inputs" in metadata["purpose"]
        assert metadata["observed_text"] == "The check passed."
    assert {row["task_id"] for row in independent_trials.controls()} == set(expected)
    assert all(row["passed"] for row in independent_trials.controls())


def test_trial_controls_export_only_for_default_without_live_metrics(tmp_path):
    root = tmp_path / "repo"
    (root / "knowledge").mkdir(parents=True)
    other = root / "orgs" / "other"
    (other / "knowledge").mkdir(parents=True)
    (other / "org.yaml").write_text("id: other\nname: Other\n", encoding="utf-8")
    for label, org in (("default", resolve_org(root)), ("other", resolve_org(root, "other"))):
        dest = tmp_path / label
        export_ui.export_ui(dest, org=org)
        rows = json.loads((dest / "evals.json").read_text(encoding="utf-8"))
        trials = [row for row in rows if row["source"] == "trials"]
        assert len(trials) == (2 if label == "default" else 0)
        assert {row["task_id"] for row in trials} == (
            {"trial-binding", "trial-independence"} if label == "default" else set()
        )
        for filename in ("agents.json", "metrics.json"):
            assert "trial-binding" not in (dest / filename).read_text(encoding="utf-8")
