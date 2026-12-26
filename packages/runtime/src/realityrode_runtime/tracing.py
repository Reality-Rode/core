"""Custom TracingProcessor exporting traces/spans to JSONL sink."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from agents.tracing import Span, Trace, TracingProcessor, add_trace_processor


class LocalJSONLTracingProcessor(TracingProcessor):
    """Custom processor writing trace/span events to local JSONL."""

    def __init__(self, path: Path | str = "traces/spans.jsonl") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def on_trace_start(self, trace: Trace) -> None:
        record = {
            "event": "trace_start",
            "trace_id": trace.trace_id,
            "name": trace.name,
            "start_time": time.time(),
        }
        self._write(record)

    def on_trace_end(self, trace: Trace) -> None:
        record = {
            "event": "trace_end",
            "trace_id": trace.trace_id,
            "name": trace.name,
            "end_time": time.time(),
        }
        self._write(record)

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
        self._write(record)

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
        self._write(record)

    def shutdown(self) -> None:
        pass

    def force_flush(self) -> None:
        pass

    def _write(self, record: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")


_REGISTERED: dict[str, LocalJSONLTracingProcessor] = {}


def _path_key(path: Path | str) -> str:
    """Return a canonical, case-normalized key for a resolved sink path."""
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def _reset_registered_processors_for_tests() -> None:
    """Clear cached processor registrations (for unit tests)."""
    _REGISTERED.clear()


def register_processor(path: Path | str = "traces/spans.jsonl") -> LocalJSONLTracingProcessor:
    """Register the processor globally for live agent runs, deduplicated by resolved path."""
    key = _path_key(path)
    existing = _REGISTERED.get(key)
    if existing is not None:
        return existing
    proc = LocalJSONLTracingProcessor(path)
    add_trace_processor(proc)
    _REGISTERED[key] = proc
    return proc


def emit_case_spans(case_id: str, task: str, path: Path) -> None:
    """Emit a trace with a knowledge_consult custom span using real SDK objects."""
    register_processor(path)
    from agents import trace, custom_span

    with trace(case_id):
        with custom_span("knowledge_consult"):
            pass
