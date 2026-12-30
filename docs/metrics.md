# What the metrics measure

Use the [dashboard calculation](../packages/pipeline/src/pipeline/dashboard_export.py) and [job reconciliation](../packages/pipeline/src/pipeline/outcomes.py) to interpret local snapshots. Use the [metrics library](../packages/metrics/src/metrics/metrics.py) for labeled datasets. Similar names have different denominators.

## Current dashboard

| Display or field | Meaning in the export |
| --- | --- |
| Recorded pass rate | Recorded passes divided by live runs after filtering workflow-completion markers. A compliant run can pass with an unknown outcome. Both `recorded_pass_rate` and the legacy `verified_task_success_rate` carry this value. |
| Role eval pass rate | Passing role evaluation records divided by all role evaluation records. |
| Knowledge consultation | Knowledge documents with positive consultation counts divided by documents in the snapshot. This measures coverage of documents. |
| Eval–pass correlation | Pearson correlation between score and recorded pass across role evaluations and live runs. The legacy field name is `eval_to_prod_correlation`. These points do not pair evals with independent production outcomes. |
| Label coverage | Jobs with a matching run and an independent effect label divided by all expected jobs. A policy failure can coexist with a successful effect. |
| Silent failure rate | Workers declaring success when the independent effect failed, divided by all labeled jobs with an explicit pass or fail declaration. Unknown declarations are excluded. |
| Independent correlation | Pearson correlation of the intake's prespecified evaluation score and the matched independent effect (pass = 1, fail = 0). The export shows the pair count. A missing score, missing label or ambiguous match contributes no pair. A constant series or fewer than two pairs gives no estimate. |
| Catch rate and judge calibration | The local export lacks replay and human judge labels. A zero sample count gives no rate estimate. |

The [session recorder](../packages/pipeline/src/pipeline/session_hook.py) keeps policy compliance and declared outcome separate. A missing denominator gives an unavailable rate. See the [UI reference](ui-spec.md) for current views.

## Interpreting the dashboard

A verified job needs both policy compliance and an independently confirmed effect. Track failed, pending and missing runs separately. Approval is a separate owner decision. With no registered jobs, the success rate is unknown. A recorded run can pass while the intended effect is unknown. A workflow completion marker belongs to technical history. Practice checks, verification controls and other checks remain separate from live activity. The benchmark's required subset contains basic development scenarios. A pass on that subset can coexist with failures elsewhere.

A snapshot covers the records available at export time. Consecutive snapshots can include the same work. Document coverage means a document was supplied at least once. Its inclusion cannot establish that it was followed. If every score repeats the recorded pass flag, agreement alone cannot establish predictive performance.

## Review pass-backs

Overview reads the selected checkout and organization. Use the [review ledger](review-ledger.md) to
register requests before a review, including clean approvals. An unlinked legacy turn supplies no
decision. Start by matching the next 20 requests against the coordinator’s assignment list.
Coverage only measures registered requests. Investigate omissions before comparing teams.

The first-review denominator counts decided first requests per work item, workflow run, team and
gate. The numerator counts returns, including optional changes requiring resubmission. Only a
confirmed high or critical finding causing a return counts toward the high rate. Unknown impact
makes that rate a lower bound. Advisory findings still contribute to the severity mix.
Repeat work counts items returned twice or more in the window. Each finding counts once per
item and gate at its highest recorded severity. The rolling window uses the request time in UTC,
so an old first request never turns a recent repair into a new first review. Canceled requests
are excluded from coverage. Missing denominators are unavailable. Snapshot counts can overlap.

### Check the first real assignment

Rehearse from the repository root with `python -B -m pytest -q packages/pipeline/tests/test_review_capture.py`. This uses disposable stores and no provider calls. The mixed fixture reconciles eight code-review IDs. One cancellation leaves seven eligible requests. Five have decisions, one remains open and one has conflicting receipts. Two of three decided first rounds returned, one high and one unrated. Both corrections passed, giving two returns in five decided rounds. Separate loss tests remove a synthetic acceptance or return event and expect zero decisions out of one eligible request.

1. Before dispatch, note the checkout, organization, source, gate, work item, round and exact submission in the private assignment log. Follow the [legacy registration](review-ledger.md#open-a-request-at-assignment) or [managed assignment](managed-reviews.md) instructions. Keep the first request in the sample even if evidence goes missing.
2. Check the request twice, at assignment and after the verdict. From the selected checkout with its Python packages loaded, run the following locally. Replace the organization, source and request ID. For managed reviews, compare the printed predecessors with the assigned inputs. For legacy reviews, match the registration receipt and rehash the reviewed bytes before recording the decision.

```python
from pathlib import Path
from pipeline.org_context import resolve_org
from pipeline.review_metrics import load_reviews, summarize_reviews

org = resolve_org(Path.cwd(), "default")
expected = ("legacy", "save-review-1")
rows = load_reviews(org.data_dir, org.org_id)
matches = [r for r in rows if r["gate"] == "review" and (r["source"], r["request_id"]) == expected]
if len(matches) != 1:
    raise SystemExit("Expected one matching code-review assignment. Check registration, filters and store.")
row = matches[0]
print(row["round"], row["status"], row["decision"], row.get("predecessor_submission_ids"))
print(summarize_reviews(rows)["all"]["review"])
```

3. In Overview, choose **All requests** under **How often does work come back?** Compare **Code review** with `reviews.all.review` in the refreshed `metrics.json` and the latest `history.jsonl` entry. On an otherwise quiet ledger, assignment adds one to `coverage.n`. A linked verdict changes open to decided and adds one to `coverage.count` and `all_rounds.n`. Only round one increments `first.n`. An identical retry changes none of these. With concurrent activity, reconcile all intervening IDs privately.
4. A zero denominator gives no rate. With no eligible assignments in the independent log, an empty report is expected. With an expected ID absent, check the selected checkout and organization, registration receipt, gate, drill or mock filters and source readability. The 30-day view uses assignment time. An open request needs a linked verdict. Investigate missing, conflicting or invalid evidence before continuing. Never backfill a verdict from a passing turn, or publish IDs, findings or raw receipts.

### First 20 code-review requests

Use the [fixed-sample procedure](review-baseline.md) to declare the window, check independent assignment files against exact receipts and reproduce the aggregate counts.

Use one organization and an agreed start time. The coordinator records the next 20 consecutive real code-review assignments privately, including clean approvals and repeat rounds. Keep test, security and experimental gates out of this sample. A retried delivery for the same request counts once. Use the [ledger](review-ledger.md) or [managed review rules](managed-reviews.md) for the relevant source.

1. Match each assignment to its source, request ID, round and exact submission. Keep missing registrations visible in the reconciliation. Record canceled, conflicting, invalid and still-open requests separately. Never replace a difficult case with a later approval.
2. Report matched assignments out of 20 alongside registered-request coverage, decided first rounds, first returns, high-impact returns, all-round returns and items returned more than once. Show counts and denominators. The dashboard uses a rolling 30-day window, so reconcile the fixed sample separately if the window includes other work or loses early requests.
3. Check the counts against the [aggregation code](../packages/pipeline/src/pipeline/review_metrics.py). For example, six decided first rounds with two returns and two accepted repairs give 2/6 first-round returns and 2/8 across all rounds. A canceled ninth request changes neither rate.
4. Resolve discrepancies before comparing teams. Select a confirmed recurring finding for a [private replay](review-cases.md), or record why none qualifies. Share only approved aggregates. This baseline alone cannot establish that changing an instruction caused an improvement.

## Cost and efficiency

- Count closed reviewed runs with status `COMPLETED`, `BLOCKED`, `INVALIDATED` or `ERROR`. Exclude baseline runs. Count a batch once. Direct session usage has its own ledger.
- First-try completions require one recorded attempt. Repeated runs have more than one attempt, including unsuccessful runs. An absent or empty attempt list leaves the attempt count unknown.
- Divide the estimated cost of **all closed runs** by the number completed. Missing any closed price or having no completions makes this figure unavailable. For example, two synthetic completions costing $0.10 and $0.15 and a blocked run costing $0.05 give $0.30 / 2 = $0.15 per completion.
- Compare completed runs with a recorded baseline difference once each. Positive savings mean lower usage or cost, negative savings mean higher usage or cost, and zero means no change. Token comparisons include all matches. Cost comparisons cover only priced matches. A token is a unit of model text. Token volume alone cannot establish price.
- Estimates use available model rates. Actual invoices, labor, time saved and cost per verified job would require additional evidence.

## Reproduce the integrity checks

With the workspace packages on the Python path, run these commands at the checkout root. The tests use temporary stores and synthetic data.

```sh
python -B -m pytest -q --import-mode=importlib packages/harness/tests/test_trial_evidence.py packages/pipeline/tests/test_outcomes.py
python -B -m pipeline.export_ui --org default --repo . --out results/outcome-check
```

In `results/outcome-check/evals.json`, filter on `agent_id == "outcome-integrity"`. The four controls check a fresh write, a no-op after that write, a stale revision and an intake row with no run. A passing negative control means the false success was caught. These checks never supply production labels. The [runner](../packages/harness/src/harness/runner.py) requires each expected key to be recorded during this attempt and read back from the store. `RunResult.verification` reports the effect separately from schema and judge checks. A direct verifier snapshot has no trial history.

The [cross-industry checks](./plans/portability.md) repeat six controls across two synthetic projects. Filter by source `portability` in the Default export. These results stay outside production denominators. The separate `trial` source checks the P12B evidence rules with synthetic records. It never reads local project files. An independent comparison requires a private [trial report](./plans/portability.md#p12b-project-trials), including both owners’ decisions.

## Record a supervised job

Use a **trusted local operator** and a fresh job and run ID for every attempt. Protect the files from workers and keep them out of source control. This reporting path assumes trusted writers. It cannot authenticate a writer, detect edited history or restrict a worker's filesystem access. Use synthetic projects until those controls exist.

1. Before execution, write one row per expected attempt to `data/production/intake.jsonl`. For a named organization, use its own `orgs/<org>/data/production/`. Bind the exact session turn ID from the [recorder](../packages/pipeline/src/pipeline/session_hook.py), the operation and an immutable target revision. Omit `eval_score` unless a separate evaluation already exists. Scores range from 0 to 1.

   ```json
   {"org_id":"default","job_id":"job-7","run_id":"run-build7-1","operation_id":"build-7","revision":"rev-b","approval_required":true,"eval_score":0.8}
   ```

2. Run the assignment through normal admission and recording. The exporter reads `compliant` and `outcome` from that checkout's `data/role-runs.jsonl`. It ignores workflow completion markers and any worker-supplied verification fields.
3. Have a separate reader check the actual result against the operation and revision. Save its observation in `evidence.jsonl` beside the intake. Use `passed` or `failed`. Omit the row if the effect is unknown. A prior build of `rev-a` cannot validate `rev-b`.

   ```json
   {"org_id":"default","job_id":"job-7","run_id":"run-build7-1","operation_id":"build-7","revision":"rev-b","effect":"passed"}
   ```

4. If owner approval is required, record a separate row in `decisions.jsonl` with the same five identifiers and `"approval":"accepted"` or `"approval":"rejected"` in place of `effect`. Until then the decision stays pending. Technical verification never grants permission to publish.
5. Run the export above for the selected organization. Inspect `metrics.json` → `job_outcomes` or the dashboard Overview. Only the selected data directory supplies job evidence, even when legacy pass history spans worktrees. Job detail uses intake order and fixed labels. Raw evidence stays local.

Treat these three files as snapshots with one row per job in each file. Conflicting job or run IDs block verification. Multiple observations or decisions for the same job make that label unavailable. Invalid records are counted separately. Correct the input before drawing conclusions. Every valid intake row falls into exactly one group.

| Group | Rule |
| --- | --- |
| Missing | No run matched the expected ID. |
| Pending | Ambiguous identity, missing or stale evidence, or unknown policy with no confirmed failure. |
| Failed | A matched run failed policy or its independent effect check failed. |
| Verified | The policy passed and the independent reader confirmed the exact effect. Owner approval is separate. |

## Metrics on labeled data

- **Catch rate** asks which known failures an evaluation or replay would have detected. Identify the failure population, pairing rule and replay window.
- **Eval-to-production correlation** compares evaluation scores with independently labeled outcomes for matched tasks. Report the number of matched observations, label coverage and variation.
- **Knowledge consultation by run** counts distinct runs with reported knowledge use. Pass all eligible run IDs to include runs with no consult log in the denominator.
- **Verified success and silent failure** use the fractions of supplied production outcomes marked verified or silently failed. Track missing labels separately.
- **Judge calibration** compares judge scores with reference labels. Include sample count, bias and variance.

See [fixture thresholds](baselines.md) for CI. They do not authorize customer deployments.

## Proposed studio reporting

The [studio benchmark](plans/studio-benchmarks.md) will add repeated technical success, creative acceptance, rework, owner minutes and total cost per accepted change. Include unsuccessful work in costs. Keep raw clips and private records out of shared reports.
