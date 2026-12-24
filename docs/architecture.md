# RealityRode Architecture

## High-Level Components

### Knowledge Stack
- Storage: Git repository of structured Markdown + YAML frontmatter.
- Serving: MCP server exposing tools for retrieval, search, and metadata.
- Schema: id, type, source, owner, confidence, effective_from, effective_to, supersedes, tags.
- Update flow: Production signal or human → proposed PR → review → merge.

### Evaluation Harness
- Runner: Orchestrates agent runs with configurable fault injection.
- Fault library: timeouts, partial responses, schema drift, rate limits, tool unavailability.
- Scorers: Deterministic checks, multi-run consistency (pass^k), calibrated LLM judges.
- Outcome verifier: Asserts against systems of record (databases, APIs, expected side effects).
- CI integration: Gates that fail builds on metric regression.

### Instrumentation (OpenAI Agents SDK)
- Custom span processors for tracing.
- Function tools that log knowledge consultation and outcome checks.
- Export of traces + scores to telemetry backend.

### Measurement Layer
- Aggregates traces, scores, and production outcomes.
- Computes the primary metrics (catch rate, correlation, etc.).
- Feeds the UI and CI gates.

## Data Flow
1. Agent run (production or eval) → traces + knowledge lookups.
2. Outcome verification against system of record.
3. Metrics computation.
4. Failures can generate proposed knowledge updates or new eval cases.
5. Updated knowledge or evals feed back into subsequent runs.

## Initial Stack
- Runtime: OpenAI Agents SDK
- Knowledge: Git + MCP
- Tracing: OpenAI Agents spans + custom processors
- Storage for metrics: To be decided (start with local/JSON, move to proper backend)
