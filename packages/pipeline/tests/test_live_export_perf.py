import json
from pathlib import Path

from pipeline import export_ui, injector, role_injection_export, usage


def test_export_reuses_frontmatter_without_sharing_results(tmp_path, monkeypatch):
    frontmatter = "id: policy-cache-test\nmodel_hints: {openai: original}"
    calls = []
    safe_load = injector.yaml.safe_load

    def track_load(text):
        if text == frontmatter:
            calls.append(text)
        return safe_load(text)

    monkeypatch.setattr(injector.yaml, "safe_load", track_load)

    def records(**kwargs):
        parsed = injector._parse_frontmatter(f"---\n{frontmatter}\n---\nRecords")
        assert parsed["model_hints"]["openai"] == "original"
        parsed["model_hints"]["openai"] = "changed"
        return []

    def traces(**kwargs):
        parsed = injector._parse_frontmatter(f"---\n{frontmatter}\n---\nTraces")
        assert parsed["model_hints"]["openai"] == "original"
        return []

    def skip_benchmark(**kwargs):
        raise ValueError("no cases")

    monkeypatch.setattr(export_ui, "role_injection_records", records)
    monkeypatch.setattr(export_ui, "role_injection_traces", traces)
    monkeypatch.setattr(export_ui, "run_injection_benchmark", skip_benchmark)
    for count in (1, 2):
        export_ui.export_ui(
            tmp_path / f"out-{count}", data_dir=tmp_path / "data",
            knowledge_dir=tmp_path / "knowledge",
        )
        assert len(calls) == count


def test_role_projections_share_an_evaluation_only_within_one_export(tmp_path, monkeypatch):
    calls = []

    def evaluate(knowledge_dir, evals_dir, *, active_roles):
        calls.append((knowledge_dir, evals_dir, active_roles))
        return []

    def skip_benchmark(**kwargs):
        raise ValueError("no cases")

    monkeypatch.setattr(role_injection_export, "_evaluate_all", evaluate)
    monkeypatch.setattr(export_ui, "run_injection_benchmark", skip_benchmark)
    for count in (1, 2):
        export_ui.export_ui(
            tmp_path / f"output-{count}", data_dir=tmp_path / "data",
            knowledge_dir=tmp_path / "knowledge",
        )
        assert calls == [(tmp_path / "knowledge", None, None)] * count


def test_usage_indexes_each_role_runs_file_once_and_reloads_it(tmp_path, monkeypatch):
    data = tmp_path / "data"
    sessions = data / "role-sessions"
    sessions.mkdir(parents=True)
    for session, turn in [("first", "turn-a"), ("second", "turn-b")]:
        (sessions / f"{session}.json").write_text(json.dumps({
            "org_id": "studio", "usage_turns": [turn],
            "usage_turn_roles": {turn: ["explicit-role"]},
        }), encoding="utf-8")

    runs_file = data / "role-runs.jsonl"

    def run(session, index, turn, role, source="codex", org_id="studio"):
        return json.dumps({
            "id": f"run-{session}-{index}", "agent_id": role, "org_id": org_id,
            "meter": {"source": source, "id": turn},
        })

    run_lines = [
        "invalid json",
        run("first", 1, "turn-a", "first-role"),
        run("second", 1, "turn-b", "second-role"),
        run("first", 2, "turn-b", "wrong-turn"),
        run("other", 1, "turn-a", "wrong-session"),
        run("second", 2, "turn-b", "wrong-source", "routing"),
        run("second", 3, "turn-b", "wrong-org", org_id="other"),
    ]
    runs_file.write_text("\n".join(run_lines) + "\n", encoding="utf-8")
    log = tmp_path / "rollout.jsonl"
    events = [
        {"payload": {"cwd": str(tmp_path), "id": "thread"}},
        *(
            {
                "type": "event_msg", "timestamp": str(index),
                "payload": {"type": "task_started", "turn_id": turn},
            }
            for index, turn in enumerate(("turn-a", "turn-b", "foreign"))
        ),
    ]
    log.write_text("\n".join(map(json.dumps, events)) + "\n", encoding="utf-8")
    cache = data / "experiments" / "usage" / f"{log.stem}.json"
    cache.parent.mkdir(parents=True)
    cache.write_text("invalid cache", encoding="utf-8")
    monkeypatch.setattr(usage, "logs", lambda: [log])
    monkeypatch.setattr(usage, "_log_scopes", lambda root: ([root], None))
    scans = []
    turns = usage.turns

    def track_scan(stream):
        scans.append(Path(stream.name))
        return turns(stream)

    monkeypatch.setattr(usage, "turns", track_scan)
    reads = []
    read_text = Path.read_text

    def track_read(path, *args, **kwargs):
        if path == runs_file:
            reads.append(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", track_read)
    result = usage.collect(tmp_path, org_id="studio", data_dir=data)
    assert reads == [runs_file]
    assert scans == [log]
    assert {row["id"]: row["roles"] for row in result["rows"]} == {
        "turn-a": ["explicit-role", "first-role"],
        "turn-b": ["explicit-role", "second-role"],
    }

    with runs_file.open("a", encoding="utf-8") as handle:
        handle.write(run("first", 3, "turn-a", "new-role") + "\n")
    result = usage.collect(tmp_path, org_id="studio", data_dir=data)
    assert reads == [runs_file, runs_file]
    assert scans == [log, log]
    assert cache.read_text(encoding="utf-8") == "invalid cache"
    assert {row["id"]: row["roles"] for row in result["rows"]} == {
        "turn-a": ["explicit-role", "first-role", "new-role"],
        "turn-b": ["explicit-role", "second-role"],
    }


def test_scoped_usage_skips_logs_without_eligible_turns(tmp_path, monkeypatch):
    data = tmp_path / "data"
    sessions = data / "role-sessions"
    sessions.mkdir(parents=True)
    (sessions / "ours.json").write_text(
        json.dumps({"org_id": "studio", "meter": {"source": "unavailable"}}),
        encoding="utf-8",
    )
    (sessions / "foreign.json").write_text(
        json.dumps({"org_id": "other", "usage_turns": ["foreign-turn"]}),
        encoding="utf-8",
    )

    def unexpected_scan(*args):
        raise AssertionError("scoped collection with no labels should skip the log scan")

    monkeypatch.setattr(usage, "_log_scopes", unexpected_scan)
    monkeypatch.setattr(usage, "logs", unexpected_scan)
    result = usage.collect(tmp_path, org_id="studio", data_dir=data)
    assert result["missing"] == ["ours"]
    assert [(row["id"], row["status"]) for row in result["rows"]] == [
        ("session:ours", "unavailable")
    ]
