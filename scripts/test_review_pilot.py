"""Real ledger operations in a disposable checkout. No live assignments."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from pipeline import review_events
from review_pilot import report


@pytest.fixture
def pilot(tmp_path):
    directory = tmp_path / "private"
    directory.mkdir()
    repo = tmp_path / "checkout"
    repo.mkdir()
    manifest = {
        "declared_at": "2020-01-01T00:00:00Z", "start": "2020-01-02T00:00:00Z",
        "org": "default", "repo": str(repo), "gate": "review", "limit": 20,
        "logs": "issue-*.jsonl",
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))
    (directory / "issue-a.jsonl").touch()
    return directory, repo / "data"


def write(directory, *rows, name="a"):
    with (directory / f"issue-{name}.jsonl").open("a", encoding="utf-8") as stream:
        for row in rows:
            print(json.dumps(row), file=stream)


def actor(role):
    return dict(session_id=role, role_id="role-" + role, workflow_id="feature-delivery",
                workflow_run_id="fixture", org_id="default")


def register(data, number, *, item=None, parent=None):
    payload = dict(
        request_id=f"private-{number}", work_item_id=item or f"item-{number}", gate="review",
        submission_id=f"revision-{number}", submission_digest="a" * 64,
        parent_submission_id=parent, brief_revision="plan", criteria=[],
    )
    receipt = review_events.open_request(data, actor("implementer"), actor("reviewer"), payload)
    return dict(payload, org="default", source="legacy", round=receipt["round"],
                requested_at=receipt["requested_at"])


def decide(data, row, verdict, high=False):
    findings = []
    if high:
        findings.append(dict(finding_id="bug", severity="high", caused_return=True,
                             optional_item="guard", expected="single", observed="private double write",
                             category="behavior"))
    review_events.append_decision(data, actor("reviewer"), dict(
        request_id=row["request_id"], event_id=row["request_id"] + "-" + verdict,
        submission_digest=row["submission_digest"], decision=verdict, findings=findings,
    ))


def test_reconstruct_mixed_rounds(pilot):
    directory, data = pilot
    assert report(directory)["registered"]["coverage"]["value"] is None
    first = register(data, 1)
    decide(data, first, "return", high=True)
    repair = register(data, 2, item="item-1", parent="revision-1")
    decide(data, repair, "return")
    clean = register(data, 3)
    decide(data, clean, "accept")
    unknown = register(data, 4)
    decide(data, unknown, "return")
    canceled = register(data, 5)
    review_events.resolve_request(data, actor("coordinator"), dict(
        request_id="private-5", event_id="cancel", reason="withdrawn"))
    conflict = register(data, 6)
    decide(data, conflict, "accept")
    decide(data, conflict, "return")
    pending = register(data, 7)
    write(directory, first, repair, clean, unknown, canceled, conflict, pending, clean)
    result = report(directory)
    assert result["assigned"] == result["matched"] == 7
    assert result["retries"] == 1
    assert "private" not in json.dumps(result)
    gate = result["registered"]
    assert gate["requests"] == dict(open=1, canceled=1, missing=0, conflict=1, invalid=0)
    assert gate["repeat_items"] == gate["unclassified_returns"] == 1
    for field, count, n in [("coverage", 4, 6), ("first", 2, 3), ("high", 1, 3), ("all_rounds", 3, 4)]:
        assert gate[field] == dict(count=count, n=n, value=count / n)


def test_preserve_first_twenty_across_files(pilot):
    directory, data = pilot
    rows = [register(data, n) for n in range(21)]
    decide(data, rows[-1], "accept")
    write(directory, *rows[1:], name="a")
    write(directory, {**rows[0], "request_id": None, "requested_at": "2020-01-02T00:00:00Z"}, name="b")
    result = report(directory)
    assert (result["assigned"], result["matched"], result["unlogged_receipts"]) == (20, 19, 1)
    assert result["gaps"]["unregistered"] == 1
    assert result["registered"]["coverage"] == dict(count=0, n=19, value=0)


@pytest.mark.parametrize("change", [
    {"round": 2}, {"submission_digest": "b" * 64}, {"submission_id": "other"},
    {"work_item_id": "other"}, {"requested_at": "2021-01-01T00:00:00Z"},
])
def test_mismatch_and_inconsistent_retry(pilot, change):
    directory, data = pilot
    row = register(data, 1)
    decide(data, row, "accept")
    write(directory, {**row, **change})
    assert report(directory)["gaps"]["mismatch"] == 1
    write(directory, row)
    result = report(directory)
    assert result["gaps"]["ambiguous"] == 1
    assert result["matched"] == 0


def test_scope_and_bad_clock(pilot):
    directory, data = pilot
    row = register(data, 1)
    for excluded in (dict(org="studio"), dict(environment="drill"), dict(gate="security-review"),
                     dict(experiment_id="trial"), dict(requested_at="2020-01-01T23:59:59Z")):
        write(directory, {**row, **excluded})
    assert report(directory)["assigned"] == 0
    write(directory, {**row, "requested_at": "2020-01-02T00:00:00"})
    with pytest.raises(ValueError, match="UTC"):
        report(directory)


def test_managed_requires_all_predecessors(pilot, monkeypatch):
    directory, _ = pilot
    row = dict(source="managed", request_id="managed:id", work_item_id="run", org="default",
               gate="review", round=1, requested_at="2020-01-02T00:00:00Z",
               predecessor_submission_ids=["left", "right"])
    write(directory, row)
    receipt = dict(row, status="missing")
    monkeypatch.setattr("review_pilot.review_metrics.load_reviews", lambda *_: [receipt])
    assert report(directory)["registered"]["requests"]["missing"] == 1
    receipt["predecessor_submission_ids"] = ["left"]
    assert report(directory)["gaps"]["mismatch"] == 1


def test_offset_preserves_utc_cutoff_and_retry_identity(pilot):
    directory, data = pilot
    row = register(data, 1)
    instant = datetime.fromisoformat(row["requested_at"])
    local = instant.astimezone(timezone(timedelta(hours=-5))).isoformat()
    write(directory, {**row, "requested_at": local}, row,
          {**row, "request_id": None, "requested_at": "2020-01-01T18:59:59-05:00"})
    result = report(directory)
    assert result["matched"] == result["assigned"] == result["retries"] == 1
