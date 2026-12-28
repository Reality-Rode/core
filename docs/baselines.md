# Measurement targets and fixture thresholds

See the [metric definitions](metrics.md). The [injection gate](injection-benchmark.md) and [proposed studio decision rule](plans/studio-benchmarks.md#proposed-decision-rule) use separate criteria.

## Aspirational SLOs

| Metric                  | Target |
|-------------------------|--------|
| Catch rate              | ≥ 60%  |
| Correlation             | ≥ 0.7  |
| Knowledge consultation  | ≥ 80%  |
| Verified success        | ≥ 85%  |
| Silent failure          | ≤ 5%   |
| Judge calibration       | ≥ 85%  |

## Metrics CI thresholds

The [metrics CI job](../packages/metrics/src/metrics/ci_gate.py) checks a fixed test dataset. These thresholds detect fixture regressions. They do not establish production readiness.

| Metric                       | Limit |
|------------------------------|-------|
| catch_rate                   | ≥ 0.5 |
| verified_success_rate        | ≥ 0.5 |
| silent_failure_rate          | ≤ 0.5 |
| knowledge_consultation_rate  | ≥ 0.4 |

See the [configured values](../packages/metrics/baselines.json) and [comparison direction](../packages/metrics/src/metrics/metrics.py#L380-L404).
