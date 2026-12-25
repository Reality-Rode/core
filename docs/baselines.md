# Baselines

## Aspirational SLOs

| Metric                  | Target |
|-------------------------|--------|
| Catch rate              | ≥ 60%  |
| Correlation             | ≥ 0.7  |
| Knowledge consultation  | ≥ 80%  |
| Verified success        | ≥ 85%  |
| Silent failure          | ≤ 5%   |
| Judge calibration       | ≥ 85%  |

## CI floors

These are intentionally lower than the aspirational SLOs (different purpose: gate regressions in CI vs. long-term production targets).

| Metric                       | Floor |
|------------------------------|-------|
| catch_rate                   | 0.5   |
| verified_success_rate        | 0.5   |
| silent_failure_rate          | 0.5   |
| knowledge_consultation_rate  | 0.4   |

Source: `packages/metrics/baselines.json`
