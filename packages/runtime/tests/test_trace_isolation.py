"""Regression checks for project-local trace sinks in a shared process."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from agents.tracing import CustomSpanData
from agents.tracing.provider import DefaultTraceProvider

from realityrode_runtime import hello, tracing


MARKER_A = "rr-synthetic-project-a"
MARKER_B = "rr-synthetic-project-b"
UNSCOPED = "rr-synthetic-unscoped"
SINK = Path("traces/spans.jsonl")
EVENTS = ["trace_start", "span_start", "span_end", "trace_end"]


@pytest.fixture
def provider(monkeypatch):
    provider = DefaultTraceProvider()
    monkeypatch.setattr(tracing, "add_trace_processor", provider.register_processor)
    monkeypatch.setattr(tracing, "trace", provider.create_trace)
    monkeypatch.setattr(hello, "trace", provider.create_trace)
    monkeypatch.setattr(tracing, "custom_span", lambda name: _custom_span(provider, name))
    return provider


def _custom_span(provider, name, *, parent=None):
    return provider.create_span(CustomSpanData(name=name, data={}), parent=parent)


def _events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _assert_trace(path: Path, trace_name: str, span_name: str) -> None:
    events = _events(path)
    assert [event["event"] for event in events] == EVENTS
    assert [event["name"] for event in events] == [trace_name, span_name, span_name, trace_name]
    assert len({event["trace_id"] for event in events}) == 1


def test_case_spans_route_by_resolved_working_directory(tmp_path, monkeypatch, provider):
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()

    monkeypatch.chdir(root_a)
    tracing.emit_case_spans(MARKER_A, "synthetic case", SINK)
    monkeypatch.chdir(root_b)
    tracing.emit_case_spans(MARKER_B, "synthetic case", SINK)

    # Moving CWD cannot retarget the existing processor for A.
    processor_a = tracing.register_processor(root_a / SINK)
    assert processor_a.path == (root_a / SINK).resolve()
    with provider.create_trace(UNSCOPED):
        with _custom_span(provider, UNSCOPED):
            pass

    _assert_trace(root_a / SINK, MARKER_A, "knowledge_consult")
    _assert_trace(root_b / SINK, MARKER_B, "knowledge_consult")


@pytest.mark.asyncio
async def test_interleaved_tasks_keep_their_own_sink(tmp_path, provider):
    a_started = asyncio.Event()
    b_started = asyncio.Event()
    paths = [tmp_path / project / SINK for project in ("a", "b")]

    async def emit(marker, path, started, other_started):
        selected = provider.create_trace(marker, metadata={})
        with tracing.trace_sink(path, selected), selected:
            started.set()
            await other_started.wait()
            with _custom_span(provider, marker):
                await asyncio.sleep(0)

    await asyncio.wait_for(
        asyncio.gather(
            emit(MARKER_A, paths[0], a_started, b_started),
            emit(MARKER_B, paths[1], b_started, a_started),
        ),
        timeout=5,
    )

    _assert_trace(paths[0], MARKER_A, MARKER_A)
    _assert_trace(paths[1], MARKER_B, MARKER_B)


@pytest.mark.asyncio
async def test_nested_scope_and_exception_cleanup(tmp_path, provider):
    out_a, out_b = [tmp_path / project / SINK for project in ("a", "b")]
    outer = provider.create_trace(MARKER_A, metadata={})
    inner = provider.create_trace(MARKER_B, metadata={})
    release_child = asyncio.Event()

    async def emit_after_scope():
        await release_child.wait()
        with _custom_span(provider, "late-child", parent=inner):
            pass

    with tracing.trace_sink(out_a, outer), outer:
        with pytest.raises(RuntimeError, match="synthetic failure"):
            with tracing.trace_sink(out_b, inner), inner:
                child = asyncio.create_task(emit_after_scope())
                with _custom_span(provider, "outer-in-inner", parent=outer):
                    pass
                with provider.create_trace(UNSCOPED):
                    with _custom_span(provider, UNSCOPED):
                        pass
                with _custom_span(provider, MARKER_B):
                    raise RuntimeError("synthetic failure")
        release_child.set()
        await child
        with _custom_span(provider, "closed-inner", parent=inner):
            pass
        with _custom_span(provider, MARKER_A):
            pass

    _assert_trace(out_a, MARKER_A, MARKER_A)
    _assert_trace(out_b, MARKER_B, MARKER_B)


def test_identical_trace_ids_do_not_let_foreign_spans_cross_sinks(tmp_path, provider):
    out_a, out_b = [tmp_path / project / SINK for project in ("a", "b")]
    shared_metadata = {"purpose": "synthetic case"}
    trace_a = provider.create_trace(MARKER_A, metadata=shared_metadata)
    trace_b = provider.create_trace(MARKER_B, trace_id=trace_a.trace_id, metadata=shared_metadata)
    unscoped = provider.create_trace(UNSCOPED, trace_id=trace_a.trace_id)

    with tracing.trace_sink(out_a, trace_a), trace_a:
        assert trace_a.metadata == shared_metadata
        assert trace_a.metadata is not shared_metadata
        with _custom_span(provider, MARKER_A, parent=trace_a) as span_a:
            with tracing.trace_sink(out_b, trace_b), trace_b:
                with _custom_span(provider, "foreign-trace-parent", parent=trace_a):
                    pass
                with _custom_span(provider, "foreign-span-parent", parent=span_a):
                    pass
                with _custom_span(provider, MARKER_B, parent=trace_b):
                    pass
            with unscoped:
                with _custom_span(provider, UNSCOPED):
                    pass
            with _custom_span(provider, "closed-trace-parent", parent=trace_b):
                pass

    _assert_trace(out_a, MARKER_A, MARKER_A)
    _assert_trace(out_b, MARKER_B, MARKER_B)
    assert trace_a.metadata is shared_metadata
    assert trace_b.metadata is shared_metadata


def test_span_without_an_ownership_reference_is_dropped(tmp_path, provider):
    out = tmp_path / SINK
    selected = provider.create_trace(MARKER_A)
    ambiguous_span = _custom_span(provider, MARKER_A, parent=selected)
    with tracing.trace_sink(out, selected), selected:
        with ambiguous_span:
            pass

    assert [event["event"] for event in _events(out)] == ["trace_start", "trace_end"]


@pytest.mark.asyncio
async def test_hello_stub_and_live_route_to_their_own_sink(tmp_path, monkeypatch, provider):
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()
    monkeypatch.setattr(hello, "consult_knowledge", lambda query: MARKER_A)

    async def fake_run(*args):
        with _custom_span(provider, MARKER_B):
            return SimpleNamespace(final_output=MARKER_B)

    monkeypatch.setattr(hello.Runner, "run", fake_run)
    monkeypatch.chdir(root_a)
    assert "stub" in await hello.run_hello_world(use_stub=True)
    monkeypatch.chdir(root_b)
    monkeypatch.setattr(hello, "os", SimpleNamespace(getenv=lambda _: "synthetic-placeholder"))
    assert await hello.run_hello_world() == MARKER_B

    _assert_trace(root_a / SINK, "hello_world_run", "agent_run")
    _assert_trace(root_b / SINK, "hello_world_run", MARKER_B)


def test_threaded_registration_reuses_processor_and_keeps_traces_complete(tmp_path, provider):
    path = tmp_path / SINK
    ready = Barrier(2, timeout=5)

    def emit(marker):
        ready.wait()
        tracing.emit_case_spans(marker, "synthetic case", path)
        return tracing.register_processor(path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        result_a = pool.submit(emit, MARKER_A)
        result_b = pool.submit(emit, MARKER_B)
        assert result_a.result() is result_b.result()

    assert len(provider.get_processors()) == 1
    assert Counter(event["event"] for event in _events(path)) == Counter({event: 2 for event in EVENTS})


def test_existing_hardlink_cannot_share_another_projects_sink(tmp_path, provider):
    out_a, out_b = [tmp_path / project / SINK for project in ("a", "b")]
    tracing.emit_case_spans(MARKER_A, "synthetic case", out_a)
    out_b.parent.mkdir(parents=True)
    out_b.hardlink_to(out_a)

    with pytest.raises(ValueError, match="path without links"):
        tracing.emit_case_spans(MARKER_B, "synthetic case", out_b)

    _assert_trace(out_a, MARKER_A, "knowledge_consult")


def test_sink_replaced_after_registration_does_not_append_through_hardlink(tmp_path, provider):
    out_a, out_b = [tmp_path / project / SINK for project in ("a", "b")]
    tracing.emit_case_spans(MARKER_A, "synthetic case", out_a)
    selected = provider.create_trace(MARKER_B, metadata={})
    with tracing.trace_sink(out_b, selected), selected:
        out_b.rename(out_b.with_name("original.jsonl"))
        out_b.hardlink_to(out_a)
        with _custom_span(provider, MARKER_B):
            pass

    _assert_trace(out_a, MARKER_A, "knowledge_consult")
    assert [event["event"] for event in _events(out_b.with_name("original.jsonl"))] == ["trace_start"]


def test_directly_constructed_processor_can_record_without_scope(tmp_path, provider):
    path = tmp_path / SINK
    processor = tracing.LocalJSONLTracingProcessor(path)
    selected = provider.create_trace(MARKER_A)
    processor.on_trace_start(selected)
    processor.on_trace_end(selected)
    assert [event["name"] for event in _events(path)] == [MARKER_A, MARKER_A]
