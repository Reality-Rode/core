from datetime import datetime, timezone
import json

from pipeline.review_metrics import summarize_reviews


def request(item, attempt=1, *levels):
    return dict(request_id=f"{item}-{attempt}", gate="review", workflow_run_id="private-id",
                work_item_id=item, round=attempt, status="decided", decision="return" if levels else "accept",
                requested_at="2026-01-02T00:00:00Z", findings=[
                    dict(finding_id=str(i), severity=s, caused_return=True, observed="private-bug")
                    for i, s in enumerate(levels)])


def test_first_review_denominator_excludes_repairs_and_advice():
    rows = [request(i) for i in range(8)]
    rows[0]["findings"] = [dict(finding_id="a", severity="low", caused_return=False)]
    rows += [request(8, 1, "high", "low"), request(9, 1, "low"), request(8, 2), request(9, 2)]
    report = summarize_reviews(rows + rows, datetime(2026, 1, 20, tzinfo=timezone.utc))
    assert report["all"] == report["last_30_days"]
    gate = report["all"]["review"]
    assert gate["first"] == dict(n=10, count=2, value=.2)
    assert gate["high"]["value"] == .1
    assert gate["all_rounds"] == dict(n=12, count=2, value=2/12)
    assert gate["findings"] == dict(high=1, medium=0, low=3, unknown=0)
    assert report["all"]["test"]["first"]["value"] is None
    assert "private" not in json.dumps(report)


def test_unresolved_requests_and_dedupe_across_rounds():
    rows = [request(1, 1, "unknown"), request(1, 2, "high"),
            dict(request(2), status="open"), dict(request(3), status="canceled"),
            request(4), request(4, 1, "low"), dict(request(5), experiment_id="example")]
    rows[0]["requested_at"] = "2025-01-01T00:00:00Z"
    report = summarize_reviews(rows, datetime(2026, 1, 20, tzinfo=timezone.utc))
    gate = report["all"]["review"]
    assert gate["coverage"] == dict(count=2, n=4, value=.5)
    assert gate["repeat_items"] == gate["unclassified_returns"] == 1
    assert gate["high"]["count"] == 0
    assert sum(gate["findings"].values()) == 1
    assert report["last_30_days"]["review"]["first"]["value"] is None


def test_selected_checkout_isolation_and_dashboard_history(tmp_path, monkeypatch):
    from pipeline import export_ui, review_metrics

    data = tmp_path / "data"
    data.mkdir()
    (data / "role-sessions").mkdir()
    (data / "role-sessions" / "old.json").write_text(json.dumps({
        "rework_history": [{"reason": "private evidence"}],
    }), encoding="utf-8")
    dest = tmp_path / "public"

    def reviews(path, org):
        assert path == data and org == "default"
        return [request(1, 1, "critical"), request(2)]

    monkeypatch.setattr(review_metrics, "load_reviews", reviews)
    export_ui.export_ui(dest, data_dir=data)
    metrics = json.loads((dest / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["reviews"]["all"]["review"]["high"]["value"] == .5
    assert metrics["recorded_pass_rate"]["n"] == 0
    snapshot = json.loads((dest / "history.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert snapshot["reviews"] == metrics["reviews"]
    assert metrics["reviews"]["unlinked"] == 1
    assert "private" not in json.dumps(snapshot["reviews"])
