"""Hello-world agent using OpenAI Agents SDK with tracing."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from agents import Agent, Runner, function_tool, trace
from agents.tracing import gen_span_id, gen_trace_id

from .knowledge_tools import consult_knowledge
from .telemetry import LocalFileExporter
from .tracing import trace_sink

search_knowledge = function_tool(consult_knowledge)


async def run_hello_world(use_stub: bool = False) -> str:
    """Run a minimal hello-world agent.

    If OPENAI_API_KEY is absent or use_stub=True, runs in stub mode.
    Both paths emit real spans via the TracingProcessor.
    """
    traces_dir = Path("traces").absolute()
    span_file = traces_dir / "spans.jsonl"
    exporter = LocalFileExporter(traces_dir / "telemetry.jsonl")

    if use_stub or not os.getenv("OPENAI_API_KEY"):
        class _StubTrace:
            trace_id = gen_trace_id()
            name = "hello_world_run"
            metadata: dict[str, object] = {}

        stub_trace = _StubTrace()

        with trace_sink(span_file, stub_trace) as processor:
            class _StubSpan:
                span_id = gen_span_id()
                trace_id = stub_trace.trace_id
                trace_metadata = stub_trace.metadata
                name = "agent_run"
                attributes = {}

            stub_span = _StubSpan()
            processor.on_trace_start(stub_trace)
            processor.on_span_start(stub_span)
            try:
                consulted = consult_knowledge("auth")
                exporter.export(
                    {
                        "type": "knowledge_consult",
                        "query": "auth",
                        "used": consulted not in (
                            "knowledge package not installed",
                            "knowledge corpus not found",
                            "no knowledge matches",
                        ),
                        "preview": consulted[:200],
                    }
                )
            finally:
                processor.on_span_end(stub_span)
                processor.on_trace_end(stub_trace)
        result = "Hello from stub agent! (no API key)"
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
    hello_trace = trace("hello_world_run")
    with trace_sink(span_file, hello_trace), hello_trace:
        result = await Runner.run(agent, "Say hello and introduce yourself briefly.")
    exporter.export({"type": "hello_run", "mode": "live", "result": str(result.final_output)})
    return str(result.final_output)


def main() -> None:
    result = asyncio.run(run_hello_world())
    print(result)


if __name__ == "__main__":
    main()
