"""Tests for register_processor() path-based deduplication."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from realityrode_runtime import tracing


@pytest.fixture(autouse=True)
def _reset_registry():
    tracing._reset_registered_processors_for_tests()
    yield
    tracing._reset_registered_processors_for_tests()


def test_emit_case_spans_deduplicates_processor_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    add_calls: list[object] = []
    real_add = tracing.add_trace_processor

    def spy_add(proc):
        add_calls.append(proc)
        return real_add(proc)

    monkeypatch.setattr(tracing, "add_trace_processor", spy_add)

    out = tmp_path / "spans.jsonl"
    # First call registers once and emits 4 events (trace_start, span_start, span_end, trace_end).
    tracing.emit_case_spans("case-123", "t", out)
    first_lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(first_lines) == 4
    assert len(add_calls) == 1

    # Two additional calls reuse the same processor (4 lines each -> 12 total, never 4+8+12=24).
    tracing.emit_case_spans("case-123", "t", out)
    tracing.emit_case_spans("case-123", "t", out)
    all_lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(add_calls) == 1
    assert len(all_lines) == 12
    per_trace = Counter(rec["trace_id"] for rec in all_lines)
    assert len(per_trace) == 3
    assert all(count == 4 for count in per_trace.values())


def test_register_processor_relative_and_resolved_path_return_same_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.chdir(tmp_path)
    add_calls: list[object] = []
    monkeypatch.setattr(tracing, "add_trace_processor", lambda proc: add_calls.append(proc))

    p_rel = tracing.register_processor(Path("sub/spans.jsonl"))
    p_abs = tracing.register_processor((tmp_path / "sub" / "spans.jsonl").resolve())
    assert p_rel is p_abs
    assert len(add_calls) == 1


def test_register_processor_distinct_paths_return_distinct_processors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    add_calls: list[object] = []
    monkeypatch.setattr(tracing, "add_trace_processor", lambda proc: add_calls.append(proc))

    out_a = tmp_path / "a.jsonl"
    out_b = tmp_path / "b.jsonl"
    proc_a = tracing.register_processor(out_a)
    proc_b = tracing.register_processor(out_b)
    assert proc_a is not proc_b
    assert proc_a.path != proc_b.path
    assert len(add_calls) == 2
