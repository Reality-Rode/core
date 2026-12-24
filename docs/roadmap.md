# RealityRode Multi-Agent Parallel Roadmap

Broken down for coordinator handoff. Tracks can run in parallel where dependencies allow.

## Track A: Foundations
- Repo structure, CI skeleton, OpenAI Agents SDK integration baseline
- Tracing setup (spans for agent runs, tool calls, handoffs)
- Basic telemetry export

**Acceptance**: Agents can run with full trace capture; CI green on hello-world agent.

## Track B: Knowledge Stack ("Company Brain")
- Git-backed structured Markdown with YAML frontmatter schema (id, type, source, owner, confidence, effective dates, supersedes, tags)
- MCP server to serve knowledge to agents
- Versioning, supersedes handling, confidence scoring
- Closed-loop proposal flow (production failure → knowledge update PR)

**Dependencies**: None hard; can start immediately.
**Acceptance**: Agents can query knowledge via MCP; changes are versioned and attributable.

## Track C: Eval Harness
- Runner with fault injection library (timeouts, partial failures, schema drift, rate limits)
- Multi-run consistency scoring (pass^k)
- Outcome verifier against systems of record
- Deterministic checks + calibrated LLM judges
- CI gates that fail on regression against production-correlated metrics

**Dependencies**: Track A for tracing.
**Acceptance**: Fault injection + multi-run evals produce scores that can gate CI.

## Track D: Measurement & Telemetry
- Core metrics implementation:
  - Retrospective catch rate
  - Replay / eval-to-production correlation
  - Knowledge consultation rate
  - Verified task success rate
  - Silent failure rate
  - Judge calibration
- Dashboard data export
- Correlation computation between eval scores and production outcomes

**Dependencies**: Tracks B and C.
**Acceptance**: Metrics are computed and exported; correlation view is possible.

## Track E: Integration & Closed Loops
- Wire production failure signals into knowledge proposals and eval dataset additions
- End-to-end demo: failure → knowledge update or new eval case → improved metric
- OpenAI Agents SDK custom processors for instrumentation

**Dependencies**: All prior tracks.
**Acceptance**: Closed loop demonstrated with measurable metric improvement.

## Parallelization Notes
- A, B can start immediately.
- C can start after basic tracing (A).
- D after B+C have minimal interfaces.
- E last.
