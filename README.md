# RealityRode

Production-reality evaluation harness and knowledge stack for agentic AI.

RealityRode helps teams measure and close the gap between agent evaluations and real production behavior. It combines a realistic evaluation harness (fault injection, multi-run consistency, outcome verification against systems of record) with a Git-backed, MCP-served knowledge/context layer so agents have enforceable, versioned context and teams can track whether better context and better evals actually improve production outcomes.

## Why

Most agent pilots fail in production. The usual gaps are:
- Evals that do not reflect real tool behavior, failure modes, or multi-step consistency.
- Missing or unenforceable company knowledge/context.
- No clear signal connecting eval improvements to production success rates, silent failures, or verified task completion.

RealityRode is built to make those gaps measurable and actionable.

## Core pieces

### Evaluation harness
- Realistic tool mocks and fault injection (timeouts, partial failures, schema drift, rate limits, etc.).
- Multi-run consistency scoring (`pass^k`).
- Outcome assertions against systems of record (not just model self-reports).
- Deterministic checks + calibrated LLM judges.
- CI gates that block on regression against production-correlated metrics.

### Knowledge / context stack
- Git-backed structured Markdown with YAML frontmatter (id, type, source, owner, confidence, effective dates, supersedes, tags).
- Served via MCP so agents can retrieve and reason over versioned, attributable knowledge.
- Closed loop: production failures can propose knowledge updates or new eval cases.

### Measurement focus
We prioritize metrics that correlate with production reality:
- Retrospective catch rate (failures caught by the harness before they ship).
- Eval-to-production correlation / replay correlation.
- Knowledge consultation rate.
- Verified task success rate.
- Silent failure rate.
- Judge calibration against human or system-of-record ground truth.

## Status

Early design and implementation planning. Using OpenAI Agents SDK as the initial runtime. Architecture, metrics definitions, and UI direction are being refined.

## License

Apache License 2.0. See [LICENSE](LICENSE).
