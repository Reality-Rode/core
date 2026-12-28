"""Custom TracingProcessor exporting traces/spans to JSONL sink."""

from __future__ import annotations

import json
import os
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any, Protocol

from agents.tracing import Span, Trace, TracingProcessor, add_trace_processor, custom_span, trace


class _TraceIdentity(Protocol):
    @property
    def trace_id(self) -> str: ...


@dataclass(eq=False)
class _TraceSink:
    processor: LocalJSONLTracingProcessor
    trace: _TraceIdentity
    metadata: dict[str, Any] | None
    active: bool = True


_ACTIVE_SINK: ContextVar[_TraceSink | None] = ContextVar("active_local_trace_sink", default=None)


class LocalJSONLTracingProcessor(TracingProcessor):
    """Custom processor writing trace/span events to local JSONL."""

    def __init__(self, path: Path | str = "traces/spans.jsonl", *, scoped: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._scoped = scoped
        self._write_lock = Lock()

    def on_trace_start(self, trace: Trace) -> None:
        record = {
            "event": "trace_start",
            "trace_id": trace.trace_id,
            "name": trace.name,
            "start_time": time.time(),
        }
        self._write(record, trace=trace)

    def on_trace_end(self, trace: Trace) -> None:
        record = {
            "event": "trace_end",
            "trace_id": trace.trace_id,
            "name": trace.name,
            "end_time": time.time(),
        }
        self._write(record, trace=trace)

    def on_span_start(self, span: Span) -> None:
        span_name = getattr(span, "name", "") or getattr(getattr(span, "span_data", None), "name", "")
        record = {
            "event": "span_start",
            "span_id": getattr(span, "span_id", ""),
            "trace_id": getattr(span, "trace_id", ""),
            "name": span_name,
            "start_time": time.time(),
            "attributes": getattr(span, "attributes", {}),
        }
        self._write(record, span=span)

    def on_span_end(self, span: Span) -> None:
        span_name = getattr(span, "name", "") or getattr(getattr(span, "span_data", None), "name", "")
        record = {
            "event": "span_end",
            "span_id": getattr(span, "span_id", ""),
            "trace_id": getattr(span, "trace_id", ""),
            "name": span_name,
            "end_time": time.time(),
            "attributes": getattr(span, "attributes", {}),
        }
        self._write(record, span=span)

    def shutdown(self) -> None:
        pass

    def force_flush(self) -> None:
        pass

    def _write(
        self, record: dict[str, Any], *, trace: Trace | None = None, span: Span | None = None
    ) -> None:
        scope = _ACTIVE_SINK.get() if self._scoped else None
        if self._scoped and (scope is None or scope.processor is not self):
            return

        if scope is not None:
            if trace is not None:
                if trace is not scope.trace:
                    return
            # The SDK keeps the parent's metadata reference on spans, including those
            # with an explicit parent. Trace IDs alone can be reused across projects.
            elif scope.metadata is None or getattr(span, "trace_metadata", None) is not scope.metadata:
                return

        with self._write_lock:
            if scope is not None and (
                not scope.active
                or record["trace_id"] != scope.trace.trace_id
                or not _is_safe_sink(self.path)
            ):
                return
            with self.path.open("a", encoding="utf-8") as f:
                if scope is not None and not _is_private_file(os.fstat(f.fileno())):
                    return
                f.write(json.dumps(record) + "\n")


_REGISTERED: dict[str, LocalJSONLTracingProcessor] = {}
_REGISTRATION_LOCK = Lock()


def _is_private_file(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _is_safe_sink(path: Path) -> bool:
    """Reject links in any component and existing shared or nonregular files."""
    if any(part.is_symlink() or part.is_junction() for part in (*reversed(path.parents), path)):
        return False
    try:
        return _is_private_file(path.lstat())
    except FileNotFoundError:
        return True


def _reset_registered_processors_for_tests() -> None:
    """Clear cached processor registrations (for unit tests)."""
    with _REGISTRATION_LOCK:
        _REGISTERED.clear()


def register_processor(path: Path | str = "traces/spans.jsonl") -> LocalJSONLTracingProcessor:
    """Register a processor once per resolved path. Writes require a trace scope."""
    requested = Path(path).expanduser().absolute()
    with _REGISTRATION_LOCK:
        if not _is_safe_sink(requested):
            raise ValueError("Local trace sink must use a regular file and a path without links")
        resolved = requested.resolve()
        key = os.path.normcase(str(resolved))
        existing = _REGISTERED.get(key)
        if existing is not None:
            return existing
        processor = LocalJSONLTracingProcessor(resolved, scoped=True)
        add_trace_processor(processor)
        _REGISTERED[key] = processor
        return processor


@contextmanager
def trace_sink(path: Path | str, selected_trace: _TraceIdentity) -> Iterator[LocalJSONLTracingProcessor]:
    """Bind one trace to a sink. Spans must preserve the SDK's parent metadata reference."""
    processor = register_processor(path)
    previous_metadata = getattr(selected_trace, "metadata", None)
    metadata = None
    if hasattr(selected_trace, "metadata"):
        # Use dictionary identity for routing without adding fields to exported metadata.
        fresh_metadata = dict(previous_metadata or {})
        try:
            setattr(selected_trace, "metadata", fresh_metadata)
        except (AttributeError, TypeError):
            pass
        else:
            if getattr(selected_trace, "metadata", None) is fresh_metadata:
                metadata = fresh_metadata

    scope = _TraceSink(processor, selected_trace, metadata)
    token = _ACTIVE_SINK.set(scope)
    try:
        yield processor
    finally:
        # Child tasks may have inherited this context. Close their copy too.
        with processor._write_lock:
            scope.active = False
        _ACTIVE_SINK.reset(token)
        if metadata is not None and getattr(selected_trace, "metadata", None) is metadata:
            setattr(selected_trace, "metadata", previous_metadata)


def emit_case_spans(case_id: str, task: str, path: Path) -> None:
    """Emit a trace with a knowledge_consult custom span using real SDK objects."""
    case_trace = trace(case_id)
    with trace_sink(path, case_trace), case_trace:
        with custom_span("knowledge_consult"):
            pass
