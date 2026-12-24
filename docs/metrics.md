# RealityRode Metrics Framework

Metrics are chosen to prove progress toward reliable agentic AI infrastructure, specifically correlation between evaluation improvements and production outcomes.

## Primary Metrics

### Retrospective Catch Rate
Percentage of production failures that the harness would have caught before deployment (via replay or similar conditions).

### Replay / Eval-to-Production Correlation
Statistical correlation (Pearson/Spearman) between eval scores on a task and the verified production outcome of the same or similar task.

### Knowledge Consultation Rate
Fraction of agent runs that successfully retrieved and used relevant knowledge from the context stack.

### Verified Task Success Rate
Percentage of tasks that completed with outcome verified against a system of record (not model self-report).

### Silent Failure Rate
Percentage of runs that appeared successful to the agent but failed outcome verification or produced incorrect side effects.

### Judge Calibration
Agreement between LLM judge scores and human or system-of-record ground truth. Track bias and variance over time.

## Secondary / Supporting
- Multi-run consistency (pass^k)
- Fault injection coverage
- Mean time to detect regression
- Knowledge freshness (age of consulted documents)

## Measurement Principles
- Prefer system-of-record verification over model self-assessment.
- Track both absolute numbers and correlation with production.
- Publish baselines and targets in the repo.
- Gate CI on regressions against key metrics where feasible.
