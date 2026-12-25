# realityrode-runtime

Hello-world agent using OpenAI Agents SDK with custom tracing and telemetry export.

## Quick start

```bash
cd packages/runtime
pip install -e ".[dev]"
python -m realityrode_runtime.hello
```

Or run tests:

```bash
pytest
```

## CI

GitHub Actions runs tests with stub mode (no OpenAI key required).

## Tracing

Spans for agent runs, tool calls, handoffs are captured by a custom SpanProcessor and exported as JSONL to `traces/`.

## Telemetry

Simple Exporter interface with LocalFileExporter backend.
