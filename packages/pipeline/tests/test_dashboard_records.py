import json

from pipeline.dashboard_records import display_metadata, finalize_records


def test_scoped_references_use_only_an_approved_native_id():
    row = {"task_id": "Two tasks can have the same name", "score": 0.42}
    def fields(source, org, native):
        return display_metadata(source, row, org_id=org, native_id=native)

    refs = {
        fields("live_run", "default", "run-example-1")["record_ref"],
        fields("live_run", "default", "run-example-2")["record_ref"],
        fields("live_run", "other", "run-example-1")["record_ref"],
        fields("completion", "default", "run-example-1")["record_ref"],
    }
    assert len(refs) == 4
    assert "record_ref" not in fields("live_run", "default", None)
    assert "record_ref" not in fields("live_run", "default", "example")
    assert "record_ref" not in fields("live_run", "../other", "run-example-1")
    assert "record_ref" not in fields("approval", "default", "run-example-1")


def test_new_metadata_never_copies_arbitrary_text():
    private = "SECRET=private-artificial-private-text"
    row = {
        "task_id": private,
        "display_title": private,
        "reason": private,
        "timestamp": private,
        "passed": False,
        "score": 0.42,
    }
    metadata = display_metadata("role_check", row, org_id="default", native_id=f"injector-{private}")
    assert private not in json.dumps(metadata)
    assert "record_ref" not in metadata
    assert "occurred_at" not in metadata
    assert {**row, **metadata}["score"] == 0.42
    assert {**row, **metadata}["task_id"] == private
    assert display_metadata("arbitrary", {}, org_id="default")["source"] == "unknown"


def test_verification_control_metadata_and_event_time():
    row = {"task_id": "Fresh write verifies", "timestamp": "2026-12-28T09:00:04.523Z", "passed": True}
    info = display_metadata("verification", row, org_id="default")
    assert info["display_title"] == row["task_id"]
    assert info["occurred_at"] == row["timestamp"]
    assert "independently verified" in info["purpose"]
    assert info["observed_text"] == "The check passed."


def test_finalize_suppresses_all_ambiguous_and_missing_links():
    unique = {"record_ref": "a", "trace_ref": "trace-a", "task_id": "shared", "score": 0.73}
    duplicate = {"record_ref": "b", "trace_ref": "trace-b", "task_id": "shared", "score": 0.34}
    unlinked = {"task_id": "shared", "trace_ref": "unproven", "_trace_candidate": "private"}
    original = [unique, duplicate, {**duplicate, "score": 0.85}, unlinked]
    result = finalize_records(original)
    assert result == [
        unique,
        {"task_id": "shared", "score": 0.34},
        {"task_id": "shared", "score": 0.85},
        {"task_id": "shared"},
    ]
    assert result[0] is not original[0]
    assert original[-1]["_trace_candidate"] == "private"
