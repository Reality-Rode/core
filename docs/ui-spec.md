# RealityRode UI Specification

Inspired by Linear (clarity), GitHub (settings grouping), Stripe (layered disclosure), BambooHR (nav density), and observability tools like LangSmith/Langfuse (trace inspection). Restrained color, no gradients, high information density without clutter.

## Shell
- Left navigation: Overview, Agents, Traces, Knowledge, Evals, Correlation, Settings.
- Top bar: environment switcher, search, user.

## Key Views

### Overview Dashboard
- KPI cards: Verified Success Rate, Silent Failure Rate, Catch Rate, Correlation.
- Trend charts for primary metrics.
- Recent regressions / closed-loop actions.

### Agent Fleet
- List of agents with status, last run, success rate.
- Dependency map (handoffs).
- Click-through to individual agent detail.

### Trace Inspector
- Nested spans (agent runs, tool calls, handoffs, knowledge lookups).
- Verdict bar (pass/fail + reason).
- Side-by-side comparison of runs.
- Outcome verification status.

### Knowledge Browser
- Tree / list of Markdown documents with frontmatter.
- Heatmap of consultation frequency.
- Diff view for proposed updates.
- Confidence and effective-date indicators.

### Eval Suite Matrix
- Tasks × conditions (faults, multi-run).
- Pass^k visualization.
- Link to contributing production failures.

### Correlation Screen
- Scatter of eval score vs production outcome.
- Filters by agent, task type, time window.
- Callouts for high-leverage improvements.

## Design Principles
- Prefer tables and sparse charts over decorative elements.
- Every number should be drillable to underlying traces or documents.
- Status colors only: green / amber / red / neutral.
