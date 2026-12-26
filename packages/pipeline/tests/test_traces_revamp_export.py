"""Tests for T3: demo trace leak fix, span deduplication, timestamp preservation, and trace enrichment."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from pipeline import dashboard_export, export_ui
from pipeline.schema import TraceRow, TraceSpan
from pydantic import ValidationError


def _setup_fake_core(tmp_path: Path, span_records: list[dict], live_runs: list[dict] | None = None) -> tuple[Path, Path]:
    """Create a minimal core root with knowledge/policy-auth.md and traces/policy-spans.jsonl."""
    kdir = tmp_path / "knowledge"
    kdir.mkdir(parents=True, exist_ok=True)
    (kdir / "policy-auth.md").write_text(
        "---\nid: policy-auth\ntype: policy\nowner: sec\nconfidence: 0.9\ntags: [auth]\n---\nUse OAuth2.\n",
        encoding="utf-8",
    )
    traces_dir = tmp_path / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r) for r in span_records]
    (traces_dir / "policy-spans.jsonl").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    if live_runs:
        (data_dir / "role-runs.jsonl").write_text(
            "\n".join(json.dumps(r) for r in live_runs) + "\n",
            encoding="utf-8",
        )
    return kdir, data_dir


def test_demo_traces_filtered_and_case_spans_deduped_with_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    records: list[dict] = []
    # 3x auth-happy demo traces (duplicated processor emissions)
    for i in range(3):
        tid = f"trace_demo_happy_{i}"
        records.extend(
            [
                {"event": "trace_start", "trace_id": tid, "name": "auth-happy", "start_time": 1700000000.0 + i},
                {"event": "span_start", "trace_id": tid, "span_id": f"sp_h_{i}", "name": "knowledge_consult", "start_time": 1700000000.1 + i},
                {"event": "span_end", "trace_id": tid, "span_id": f"sp_h_{i}", "name": "knowledge_consult", "end_time": 1700000000.2 + i},
                {"event": "trace_end", "trace_id": tid, "name": "auth-happy", "end_time": 1700000000.3 + i},
            ]
        )
    # auth-timeout demo trace
    records.extend(
        [
            {"event": "trace_start", "trace_id": "trace_demo_timeout", "name": "auth-timeout", "start_time": 1700000010.0},
            {"event": "span_start", "trace_id": "trace_demo_timeout", "span_id": "sp_t", "name": "knowledge_consult", "start_time": 1700000010.1},
            {"event": "span_end", "trace_id": "trace_demo_timeout", "span_id": "sp_t", "name": "knowledge_consult", "end_time": 1700000010.2},
            {"event": "trace_end", "trace_id": "trace_demo_timeout", "name": "auth-timeout", "end_time": 1700000010.3},
        ]
    )
    # 2x duplicated emissions for non-demo case-123
    for _ in range(2):
        records.extend(
            [
                {"event": "trace_start", "trace_id": "trace_case_123", "name": "case-123", "start_time": 1700000100.0},
                {"event": "span_start", "trace_id": "trace_case_123", "span_id": "sp_123", "name": "knowledge_consult", "start_time": 1700000100.25},
                {"event": "span_end", "trace_id": "trace_case_123", "span_id": "sp_123", "name": "knowledge_consult", "end_time": 1700000100.75},
                {"event": "trace_end", "trace_id": "trace_case_123", "name": "case-123", "end_time": 1700000101.0},
            ]
        )

    kdir, data_dir = _setup_fake_core(tmp_path, records)
    monkeypatch.setattr(export_ui, "_find_core_root", lambda: tmp_path)
    out_dir = tmp_path / "out"
    export_ui.export_ui(out_dir, data_dir=data_dir, knowledge_dir=kdir)

    rows = json.loads((out_dir / "traces.json").read_text(encoding="utf-8"))
    for row in rows:
        TraceRow.model_validate(row)
        assert row.get("name") not in ("auth-happy", "auth-timeout")
        assert not str(row.get("id", "")).startswith("trace_demo_")

    runtime_rows = [r for r in rows if r["source"] == "runtime_span"]
    assert len(runtime_rows) == 1
    case_row = runtime_rows[0]
    assert case_row["id"] == "trace_case_123"
    assert case_row["name"] == "case-123"
    assert case_row["passed"] is None
    assert case_row["session_id"] is None
    assert case_row["turn"] is None
    assert case_row["timestamp"] and case_row["timestamp"].endswith("Z")
    assert len(case_row["spans"]) == 2
    assert case_row["spans"][0]["event"] == "span_start"
    assert case_row["spans"][0]["start_time"] == pytest.approx(1700000100.25)
    assert case_row["spans"][1]["event"] == "span_end"
    assert case_row["spans"][1]["end_time"] == pytest.approx(1700000100.75)


def test_empty_span_id_spans_are_preserved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    records = [
        {"event": "trace_start", "trace_id": "trace_empty_sid", "name": "case-empty", "start_time": 1700000200.0},
        {"event": "span_end", "trace_id": "trace_empty_sid", "span_id": "", "name": "step_one", "end_time": 1700000200.1},
        {"event": "span_end", "trace_id": "trace_empty_sid", "span_id": "", "name": "step_two", "end_time": 1700000200.2},
    ]
    kdir, data_dir = _setup_fake_core(tmp_path, records)
    monkeypatch.setattr(export_ui, "_find_core_root", lambda: tmp_path)
    out_dir = tmp_path / "out"
    export_ui.export_ui(out_dir, data_dir=data_dir, knowledge_dir=kdir)

    rows = json.loads((out_dir / "traces.json").read_text(encoding="utf-8"))
    target = next(r for r in rows if r["id"] == "trace_empty_sid")
    assert len(target["spans"]) == 2
    assert [s["name"] for s in target["spans"]] == ["step_one", "step_two"]


def test_live_session_enrichment_from_run_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    live_runs = [
        {
            "id": "run-rr-x-3",
            "agent_id": "role-implementer",
            "task_id": "implement traces revamp",
            "passed": True,
            "score": 0.95,
            "timestamp": "2026-12-25T22:00:00Z",
            "spans": [{"event": "span_end", "name": "role_pack", "span_id": "sp1"}],
        }
    ]
    kdir, data_dir = _setup_fake_core(tmp_path, [], live_runs=live_runs)
    monkeypatch.setattr(export_ui, "_find_core_root", lambda: tmp_path)
    out_dir = tmp_path / "out"
    export_ui.export_ui(out_dir, data_dir=data_dir, knowledge_dir=kdir)

    rows = json.loads((out_dir / "traces.json").read_text(encoding="utf-8"))
    live = next(r for r in rows if r["id"] == "run-rr-x-3")
    assert live["source"] == "live_session"
    assert live["session_id"] == "rr-x"
    assert live["turn"] == 3
    assert live["timestamp"] == "2026-12-25T22:00:00Z"
    assert live["score"] == pytest.approx(0.95)
    assert live["pattern_key"]


def test_injector_eval_has_null_session_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    kdir, data_dir = _setup_fake_core(tmp_path, [])
    monkeypatch.setattr(export_ui, "_find_core_root", lambda: tmp_path)
    out_dir = tmp_path / "out"
    export_ui.export_ui(out_dir, data_dir=data_dir, knowledge_dir=kdir)

    rows = json.loads((out_dir / "traces.json").read_text(encoding="utf-8"))
    eval_rows = [r for r in rows if r["source"] == "injector_eval"]
    assert len(eval_rows) > 0
    for row in eval_rows:
        assert row["session_id"] is None
        assert row["turn"] is None
        assert isinstance(row["score"], float)
        assert row["pattern_key"]


def test_pattern_key_clusters_deterministically_across_numbers_and_paths():
    spans_a = [
        {"event": "span_start", "span_id": "s1", "name": "role_pack", "kind": "role_pack"},
        {"event": "span_end", "span_id": "s1", "name": "role_pack", "kind": "role_pack"},
        {"event": "span_end", "span_id": "s2", "name": "scope_check", "kind": "scope_check"},
    ]
    spans_b = [
        {"event": "span_end", "span_id": "x2", "name": "scope_check", "kind": "scope_check"},
        {"event": "span_end", "span_id": "x1", "name": "role_pack", "kind": "role_pack"},
    ]
    k1 = dashboard_export.pattern_key(
        "live_session",
        "role-implementer",
        r"Fix bug 42 in D:\reality-rode\core\packages\pipeline\src\export_ui.py at 77d3369 on 2026-12-25T10:00:00Z",
        spans_a,
        True,
    )
    k2 = dashboard_export.pattern_key(
        "live_session",
        "role-implementer",
        'Fix bug 999 in packages/pipeline/src/other_file.py at e127bea4e5 on 2026-01-02T03:04:05Z',
        spans_b,
        True,
    )
    assert k1 == k2
    assert "<n>" in k1
    assert "<path>" in k1
    assert "<sha>" in k1
    assert "<ts>" in k1
    assert k1.endswith("|role_pack:1,scope_check:1|pass")

def test_trace_schema_declares_additive_fields_and_rejects_invalid_source():
    assert {"start_time", "end_time"} <= set(TraceSpan.model_fields)
    assert {
        "source",
        "session_id",
        "turn",
        "timestamp",
        "score",
        "pattern_key",
    } <= set(TraceRow.model_fields)
    ok = TraceRow.model_validate({"id": "t1", "source": "live_session", "session_id": "rr-x", "turn": 3})
    assert ok.source == "live_session"
    try:
        TraceRow.model_validate({"id": "t1", "source": "bogus"})
    except ValidationError:
        pass
    else:
        raise AssertionError("invalid source should raise ValidationError")


def test_normalize_task_template_bounds_long_slash_free_input_and_keeps_paths():
    started = time.perf_counter()
    result = dashboard_export.normalize_task_template('a' * 40000)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5
    assert result == 'a' * 120
    assert dashboard_export.normalize_task_template('packages/pipeline/src/foo.py') == '<path>'
    assert dashboard_export.normalize_task_template('/var/log/app.log') == '<path>'
    assert '<path>' in dashboard_export.normalize_task_template(
        r'Fix bug 42 in D:\reality-rode\core\packages\pipeline\src\export_ui.py'
    )
