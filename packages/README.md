# RealityRode packages

Use the [installation guide](../README.md) to install all six packages from one checkout. See the [architecture](../docs/architecture.md) for their data flow.

| Package | Responsibility |
| --- | --- |
| [runtime](runtime/README.md) | SDK example, knowledge client, tracing and local telemetry |
| [knowledge](knowledge/README.md) | Versioned documents, organization schema and MCP server |
| [harness](harness/README.md) | Fault injection, repeated trials, judges and outcome checks |
| [metrics](metrics/src/metrics/) | Measures on supplied datasets and fixture thresholds |
| [closedloop](closedloop/src/closedloop/) | Proposed knowledge and evaluation updates from failure records |
| [pipeline](pipeline/src/pipeline/) | Session admission, organization selection, role evaluation, authoring, experiments and dashboard export |
