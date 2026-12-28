# What the metrics measure

Use the [dashboard calculation](../packages/pipeline/src/pipeline/dashboard_export.py#L449-L530) to interpret local snapshots. Use the [metrics library](../packages/metrics/src/metrics/metrics.py) for labeled datasets. Similar names have different denominators.

## Current dashboard

| Display or field | Meaning in the export |
| --- | --- |
| Verified task success | Recorded passes divided by live runs after filtering workflow-completion markers. A compliant run can pass with an unknown outcome. |
| Role eval pass rate | Passing role evaluation records divided by all role evaluation records. |
| Knowledge consultation | Knowledge documents with positive consultation counts divided by documents in the snapshot. This measures coverage of documents. |
| Eval–pass correlation | Pearson correlation between score and recorded pass across role evaluations and live runs. The legacy field name is `eval_to_prod_correlation`. These points do not pair evals with independent production outcomes. |
| Catch rate, silent failures and judge calibration | No independent production failure or human judge labels in the local export. A count of zero or an unavailable value provides no rate estimate. |

The [session recorder](../packages/pipeline/src/pipeline/session_hook.py#L1709-L1717) keeps policy compliance and declared outcome separate. Do not convert legacy pass flags into verified external events. See the [UI reference](ui-spec.md) for current views.

## Metrics on labeled data

- **Catch rate** asks which known failures an evaluation or replay would have detected. Identify the failure population, pairing rule and replay window.
- **Eval-to-production correlation** compares evaluation scores with independently labeled outcomes for matched tasks. Report the number of matched observations, label coverage and variation.
- **Knowledge consultation by run** counts distinct runs with reported knowledge use. Pass all eligible run IDs to include runs with no consult log in the denominator.
- **Verified success and silent failure** use the fractions of supplied production outcomes marked verified or silently failed. Track missing labels separately.
- **Judge calibration** compares judge scores with reference labels. Include sample count, bias and variance.

See [fixture thresholds](baselines.md) for CI. They do not authorize customer deployments.

## Proposed job and studio reporting

The [runtime proposal](plans/organization-runtime.md#evidence-before-automation) adds intake reconciliation, independent verification and approval state. The [studio benchmark](plans/studio-benchmarks.md) reports repeated technical success, creative acceptance, rework, owner minutes and total cost per accepted change. Include unsuccessful work in costs. Use unavailable values for missing prices or empty denominators. Keep raw clips and private records out of shared reports.
