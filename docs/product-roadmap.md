# Product roadmap archive · Waves 0–5

**Historical record.** Use the [current roadmap](./roadmap.md) for priorities, the [architecture](./architecture.md) for current behavior and the [UI reference](./ui-spec.md) for the dashboard. This page preserves the original milestones without maintaining a second queue.

The first product question was whether better evaluations and knowledge could improve real outcomes. The early waves established ways to test that question.

| Wave | Contribution | Current reference |
| --- | --- | --- |
| 0 | Workspace layout, package boundaries and test baselines | [Packages](../packages/README.md) and [CI thresholds](./baselines.md) |
| 1 | Knowledge lookup, policy examples, tracing and local result checks | [Architecture](./architecture.md) |
| 2 | Replay, success, consultation and calibration measures | [Metric definitions and evidence limits](./metrics.md) |
| 3 | Dashboard, trace inspection and comparison | [UI reference](./ui-spec.md) |
| 4 | Failure harvesting and reviewed knowledge proposals | [Authoring](../packages/pipeline/src/pipeline/authoring.py) |
| 5 | Local HTTP mocks, recorded judges and metric storage | [Harness](../packages/harness/README.md) and [metrics store](../packages/metrics/src/metrics/store.py) |

The [original wave plan at 207b6e1](https://github.com/Reality-Rode/core/blob/207b6e1ae91f63eed40b6d6771f03b5055b110c9/docs/product-roadmap.md) retains the early UI contract, task breakdown and deferrals. Some of those tasks have since shipped. New work belongs on the current roadmap.
