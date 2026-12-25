"""Hello-world agent using OpenAI Agents SDK with tracing."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from agents import Agent, Runner, function_tool, trace

from .knowledge_tools import consult_knowledge
from .telemetry import LocalFileExporter
from .tracing import LocalJSONLTracingProcessor, register_processor

search_knowledge = function_tool(consult_knowledge)


async def run_hello_world(use_stub: bool = False) -> str:
    """Run a minimal hello-world agent.

    If OPENAI_API_KEY is absent or use_stub=True, runs in stub mode.
    Both paths emit real spans via the TracingProcessor.
    """
    traces_dir = Path("traces")
    traces_dir.mkdir(exist_ok=True)
    span_file = traces_dir / "spans.jsonl"

    # Register the real processor (live runs will use it automatically)
    processor = register_processor(span_file)

    exporter = LocalFileExporter(traces_dir / "telemetry.jsonl")

    if use_stub or not os.getenv("OPENAI_API_KEY"):
        # Stub: still emit through the real processor methods
        # Create minimal objects compatible with the processor
        class _StubTrace:
            trace_id = "stub-trace-1"
            name = "hello_world_run"

        class _StubSpan:
            span_id = "stub-span-1"
            trace_id = "stub-trace-1"
            name = "agent_run"
            attributes = {}

        processor.on_trace_start(_StubTrace())
        processor.on_span_start(_StubSpan())
        consulted = consult_knowledge("auth")
        exporter.export(
            {
                "type": "knowledge_consult",
                "query": "auth",
                "used": consulted not in ("knowledge package not installed", "knowledge corpus not found", "no knowledge matches"),
                "preview": consulted[:200],
            }
        )
        result = "Hello from stub agent! (no API key)"
        processor.on_span_end(_StubSpan())
        processor.on_trace_end(_StubTrace())
        exporter.export({"type": "hello_run", "mode": "stub", "result": result})
        return result

    # Live path — real SDK run with registered processor capturing spans
    agent = Agent(
        name="HelloAgent",
        instructions=(
            "You are a friendly hello-world agent. Greet briefly. "
            "If the user asks about policy or auth, call search_knowledge."
        ),
        tools=[search_knowledge],
    )
    with trace("hello_world_run"):
        result = await Runner.run(agent, "Say hello and introduce yourself briefly.")
    exporter.export({"type": "hello_run", "mode": "live", "result": str(result.final_output)})
    return str(result.final_output)


def main() -> None:
    result = asyncio.run(run_hello_world())
    print(result)


if __name__ == "__main__":
    main()
