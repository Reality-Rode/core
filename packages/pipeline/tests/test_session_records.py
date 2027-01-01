import json
from pathlib import Path

import pytest

from pipeline import dashboard_export, export_ui, review_events, session_records, usage
from pipeline.session_records import read_session_record, reuse_session_records

HASHES = {
    "head_sha": "a" * 40,
    "worktree_root": "/work/game",
    "dirty": {'odd "name" }\n  },\n  "task": "wrong".txt': "b" * 64, "empty": "c" * 64},
}


def _state(**changes):
    return {
        "a_first": {"nested": {"git_baseline": {"kept": True}}},
        "git_baseline": HASHES,
        "last_git_check": {"active": True},
        "org_id": "default",
        "rework_history": [{"from_role": "role-reviewer", "to_role": "role-coder", "ts": "2026-12-01T00:00:00Z"}],
        "session_id": "one",
        "studio_passed_snapshot": HASHES,
        "task": "Größe }",
        "turn": 1,
        **changes,
    }


def _expected(state):
    return {key: value for key, value in state.items() if key not in session_records.GIT_EVIDENCE}


@pytest.mark.parametrize("ascii_only", [True, False])
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("indent", [None, 1, 2, 4])
@pytest.mark.parametrize("changes", [
    {}, {"git_baseline": None}, {"git_baseline": {}}, {"studio_passed_snapshot": {"dirty": {}}},
    {"zz_last": 1}, {"git_baseline": [1, {"a": 2}]},
])
def test_reads_everything_except_git_evidence(tmp_path, ascii_only, newline, indent, changes):
    state = _state(**changes)
    path = tmp_path / "one.json"
    text = json.dumps(state, indent=indent, sort_keys=True, ensure_ascii=ascii_only)
    path.write_text(text, encoding="utf-8", newline=newline)
    assert read_session_record(path) == _expected(state)


def test_git_evidence_is_removed_before_parsing_a_saved_record():
    for newline in ("\n", "\r\n"):
        text = json.dumps(_state(), indent=2, sort_keys=True).replace("\n", newline).encode()
        trimmed = session_records._without_git_evidence(text)
        assert b"b" * 64 not in trimmed
        assert json.loads(trimmed) == _state(git_baseline={}, studio_passed_snapshot={})


def test_a_cut_off_record_is_still_unreadable(tmp_path):
    text = json.dumps(_state(), indent=2, sort_keys=True).encode()
    path = tmp_path / "one.json"
    for size in range(0, len(text) - 1, 7):
        path.write_bytes(text[:size])
        with pytest.raises(ValueError):
            read_session_record(path)


def test_records_are_reused_only_inside_one_export_and_never_shared(tmp_path):
    path = tmp_path / "one.json"
    path.write_text(json.dumps({"tags": ["first"]}), encoding="utf-8")
    with reuse_session_records():
        read_session_record(path)["tags"].append("changed")
        path.write_text(json.dumps({"tags": ["second"]}), encoding="utf-8")
        assert read_session_record(path) == {"tags": ["first"]}
    assert read_session_record(path) == {"tags": ["second"]}


def test_a_file_caught_during_a_save_is_read_again(tmp_path):
    path = tmp_path / "one.json"
    path.write_text('{"tags": ', encoding="utf-8")
    with reuse_session_records():
        with pytest.raises(ValueError):
            read_session_record(path)
        path.write_text('{"tags": []}', encoding="utf-8")
        assert read_session_record(path) == {"tags": []}


def test_an_export_reads_each_session_file_once(tmp_path, monkeypatch):
    sessions = tmp_path / "data" / "role-sessions"
    sessions.mkdir(parents=True)
    file = sessions / "one.json"
    file.write_text(json.dumps(_state(), indent=2, sort_keys=True), encoding="utf-8")
    before = file.read_bytes()
    reads = []
    read_bytes, read_text = Path.read_bytes, Path.read_text

    def track(read):
        def tracked(path, *args, **kwargs):
            if path.parent.name == "role-sessions":
                reads.append(path.name)
            return read(path, *args, **kwargs)
        return tracked

    monkeypatch.setattr(Path, "read_bytes", track(read_bytes))
    monkeypatch.setattr(Path, "read_text", track(read_text))
    export_ui.export_ui(tmp_path / "out", data_dir=tmp_path / "data", knowledge_dir=tmp_path / "knowledge")
    assert reads == ["one.json"]
    workflow = json.loads((tmp_path / "out" / "workflow.json").read_text(encoding="utf-8"))
    metrics = json.loads((tmp_path / "out" / "metrics.json").read_text(encoding="utf-8"))
    assert [row["session_id"] for row in workflow["sessions"]] == ["one"]
    assert metrics["reviews"]["unlinked"] == 1
    assert read_bytes(file) == before


def test_reports_match_a_full_read(tmp_path, monkeypatch):
    sessions = tmp_path / "role-sessions"
    sessions.mkdir()
    for name in ("one", "two"):
        state = _state(session_id=name, usage_turns=["turn-" + name], workflow_id="feature-delivery")
        (sessions / f"{name}.json").write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    (sessions / "broken.json").write_text("{", encoding="utf-8")
    monkeypatch.setattr(usage, "logs", lambda: ())

    def reports():
        return (
            dashboard_export.load_sessions([tmp_path], [], [], org_id="default"),
            review_events.triage(tmp_path, "default"),
            usage.collect(tmp_path, org_id="default", data_dir=tmp_path),
        )

    trimmed = reports()
    for module in (dashboard_export, review_events, usage):
        monkeypatch.setattr(module, "read_session_record", lambda path: json.loads(path.read_text(encoding="utf-8")))
    assert trimmed == reports()
    assert len(trimmed[0]) == 2 and trimmed[1]["unreadable"] == 1 and len(trimmed[2]["rows"]) == 2
