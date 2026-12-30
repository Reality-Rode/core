# Reconcile the first 20 code reviews

The private reconciliation for [issue #89](https://github.com/Reality-Rode/core/issues/89) covers the original fixed window. The counts remain private pending owner approval. The [disposable check](../scripts/test_review_pilot.py) exercises the method separately.

## What the pilot established

The coordinator matched the original assignment log to exact registrations and linked decisions. The dashboard also included requests outside the window. To reproduce the comparison, first check the entire ledger against the export and history from the same snapshot. Then select the original assignment keys and apply the dashboard calculation to those rows only. Keep later reviews of this report outside the sample.

No finding qualified for [the proposed instruction trial](https://github.com/Reality-Rode/core/issues/95). A work item can come back for different reasons. The recorded evidence did not establish the same failure mechanism on the same criterion and fixture version across independent incidents. Grouping by severity or counting repair rounds would overstate the evidence.

For future reviews, record the [mechanism and fixture version](review-ledger.md#record-a-verdict) when confirmed. Before proposing a trial, verify the original incidents privately and obtain approval for a minimized example. The next experiment would compare one instruction change against the current instructions on the same broken, correct and unseen cases. Check both prevented failures and unnecessary refusals. The baseline alone cannot show that a change helped.

## Before the first dispatch

One coordinator keeps a private directory **outside Git**. Before collection, save a single `manifest.json` there. Keep the original declaration and all assignment files for independent review. Use this illustrative format with an absolute checkout path, the selected organization and UTC times.

```json
{
  "repo": "/example/checkout",
  "org": "default",
  "declared_at": "2027-01-01T09:00:00Z",
  "start": "2027-01-01T10:00:00Z",
  "gate": "review",
  "limit": 20,
  "logs": "issue-*.jsonl"
}
```

Give each writer one private `issue-<number>.jsonl` file. Confirm all expected writers and files at each handoff, including empty files. Record the assignment independently of the dashboard. Before dispatch, follow [legacy registration](review-ledger.md#open-a-request-at-assignment) or the [managed procedure](managed-reviews.md). For a legacy review, hash the immutable bytes to send, verify the registration against the planned assignment and append one UTF-8 JSON line like this example.

```json
{"requested_at":"2027-01-01T10:05:00Z","source":"legacy","org":"default","gate":"review","work_item_id":"example","round":1,"submission_id":"example-v1","submission_digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","request_id":"example-r1"}
```

- Use the exact UTC request time, including fractions, and the assigned round. The reader converts explicit offsets to UTC and rejects times without a zone. If registration is missing, keep the assignment time, expected round and submission, with `request_id` set to `null`. Preserve a failed lookup even when an ID is known. Never create an assignment from a verdict.
- For `managed`, use the managed request ID, run ID as work item and the complete ordered `predecessor_submission_ids` array in place of the legacy ID and digest. Check the assigned inputs privately. A managed ID identifies the recorded submission. It cannot attest to the contents of an external file.
- Include every real assignment from the start instant onward, even clean approvals, repairs and cancellations. Keep practice runs separate. Mark any nonproduction entry with its `environment` or `experiment_id`. Exclude other gates and organizations.
- Check the open request, then [record the linked verdict](review-ledger.md#record-a-verdict) against the same submission. Keep the original assignment unchanged. An identical delivery retry needs no new line. A correction needs a new submission and request.

## Reproduce the count

Use a trusted local checkout with its package sources on the Python path. Run these commands from the repository root. Substitute the private directory for the example argument.

```sh
python -B -m pytest -q scripts/test_review_pilot.py packages/pipeline/tests/test_review_capture.py packages/pipeline/tests/test_org_isolation.py packages/pipeline/tests/test_dispatch_boundaries.py
python -B scripts/review_pilot.py /example/private-pilot
```

The [reader](../scripts/review_pilot.py) prints aggregates only. It sorts assignments by UTC time, breaking ties by filename then line. It groups retries by source and request ID before taking the first 20. Different rows for one key count as one ambiguous slot. Without an ID each line occupies a slot. Never replace gaps with later reviews.

1. Record `assigned` and `matched` out of 20. Check that matched plus the three gap counts equals assigned. Inspect unregistered requests, ambiguous keys and mismatches in the original files. Compare source, ID, time, gate, item, round and exact submission. An exact registration can still have conflicting decisions.
2. Check `unlogged_receipts` separately. These have no independent assignment key through the cutoff, including ties. Check for a missing file or dispatch, incorrect times and source exclusions. Never use a receipt alone to fill a gap. Pause interpretation for unreadable or missing stores, unresolved discrepancies or uncertain edit attribution. A managed reader can omit unreadable runs. Logs and stores rely on trusted operators.
3. For an independent check, freeze a consistent private copy of the logs and stores at the same cutoff, including later decisions on those assignments. Have another reviewer sort the original lines and join the receipts independently. Use [the dashboard checks](metrics.md#check-the-first-real-assignment) for capture. Compare the selected rows with `summarize_reviews(rows)["all"]["review"]` and the counts below. The rolling dashboard can include unrelated work or drop early reviews. Rerun after concurrent writes.

## Report only approved aggregates

Report the cutoff, assigned and matched out of 20, retries, each gap and any receipts without logs. Within the matched registrations, report the following counts and denominators. A zero denominator means unavailable.

| Measure | Calculation |
| --- | --- |
| Coverage | Decided / matched excluding cancellations. List open, missing decisions, conflicts, invalid requests and cancellations separately. |
| First returns and high-impact returns | First returns / decided first rounds and first returns with a confirmed high or critical cause / the same denominator. Report unclassified first returns and unknown findings. Unknown impact makes the high rate a lower bound. |
| All rounds and repeat work | Returns / decided rounds. Count distinct items returned at least twice within their source, team, run and gate. |

For example, the mixed disposable test matches seven registrations. One cancellation leaves coverage of 4/6. First returns are 2/3, confirmed high returns 1/3 and all returns 3/4. One item returns twice and one first return lacks a rating. These figures are synthetic.

Keep the original window fixed through independent review. Select a [private replay](review-cases.md) only when two independent confirmed incidents share a mechanism, criterion and fixture version. Otherwise record why none qualifies. Keep individual findings, identifiers, receipts and logs private.
