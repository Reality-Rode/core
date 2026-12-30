# Assigning and recording reviews

## Legacy handoff to a separate reviewer

Admit the author and reviewer separately in the same organization, team and workflow run. Keep their current roles. The reviewer must be a tester, code reviewer or security reviewer. Use the same checkout and organization throughout. Before sending the work, hash the exact frozen bytes and hand them off with the submission details. For example, with the checkout's pipeline installed in PowerShell, run

```powershell
@{
  work_item_id = "save"
  submission_id = "save-v1"
  submission_digest = (Get-FileHash -Algorithm SHA256 .\submission.patch).Hash.ToLowerInvariant()
  brief_revision = "save-brief-v1"
  criteria = @(
    @{ criterion_id = "save-once"; importance = "critical"; expected = "A second click creates no second write" }
  )
} | ConvertTo-Json -Depth 5 | python -B -m pipeline.session_hook handoff --org default --session save-author --reviewer-session save-reviewer --text "Check Save against the brief" --submission-json -
```

The handoff derives the gate from the reviewer's role and registers the request before returning instructions. Send the frozen bytes and instructions only when `review_request.status` is `open`. Keep its ID, round, timestamp and digest in the private assignment log. The operator checks the bytes again before [recording the linked verdict](review-ledger.md#record-a-verdict). A passing turn alone leaves the request open.

Retry the identical handoff after an interruption. An exact match reuses the original request, including one opened with the manual command. A closed request returns its status without instructions. If the worker disappears, the open request stays visible for [coordinator triage](review-ledger.md#triage-privately). After a return or cancellation, keep the work item, set `parent_submission_id` to the previous submission ID and supply a new submission ID and the current digest. The next round links to that parent.

Ordinary role changes have no separate reviewer or exact submission and create no review. Older clients can still use [manual registration](review-ledger.md#open-a-request-at-assignment). Never register a managed assignment through a legacy session.

## Managed review decisions

The review summary reads the selected organization's `workflow-v2.sqlite3` at one read-only snapshot. Managed feature delivery treats the run's implementation candidate and linked gate inputs as one work item. Each assigned test, code-review or security gate starts a round for its exact workflow revision and predecessor submissions. Delivery retries for the same inputs share the first assignment's request identifier and timestamp. The projection includes live Codex OAuth assignments whose exact predecessor submissions also come from live assignments. Keep drills and experiments in separate data directories.

A validated gate submission records an acceptance. A committed rejection records one return regardless of how many findings it has. The return identifies the gate and its exact predecessor, which may be a test report or review result. An exhausted budget or repeated evidence can pause repair after a return. A refusal with no predecessor carries no verdict. A canceled run or a rewind that supersedes an open request closes that request as canceled.

For code review, record `managed:` followed by the first review assignment ID, the revision and the exact predecessor submission IDs privately. Do not also register a legacy request. A mock review or a mock ancestor excludes that request. Check the [selected organization's report](metrics.md#check-the-first-real-assignment) against this record.

If a completed gate or matching rejection history survives but the decision event is lost, the request is **missing** when all possible deciding workers are eligible. It remains in coverage with no verdict or severity inferred, even if a return advanced the revision. A pending worker contribution alone does not decide a gate. If a mock peer could have decided it, the live request keeps its open or canceled state. Reconcile mixed assignments privately.

The controller saves the assignment and its dispatch event together before delivery. If a dispatch event disappears but the snapshot survives, the private report flags the missing receipt. **All requests** retains the round. A verified verdict from another worker still counts, and an explicitly canceled open request stays canceled. Otherwise the request shows as missing. Without the first assignment time it stays outside the rolling window.

The private report links each correction to the previous request at that gate. If a historical manual record matches the managed team, run, work item, gate, single predecessor ID and exact artifact digest, only the managed request contributes to the dashboard. A different work item remains independent even when its submission ID and bytes match. No manual verdict fills a gap in managed evidence. If the store cannot be read, stop reconciliation and inspect the source privately before interpreting an empty report.

The controller accepts optional `review_observations` on gate submissions and optional `finding_ratings` and `review_observations` on rejection packets. A strict live response supplies these keys as arrays or null. Older responses can omit them. Each entry carries a unique `finding_id`, a `criterion_id` or null, `severity`, `caused_return`, `category`, `expected` and `observed`. Severity can be critical, high, medium, low or unknown. The summary groups critical with high and preserves the original label for private use.

When provided, ratings cover the rejection's exact blocking finding IDs and carry `caused_return: true`. Advisory observations use distinct IDs and `caused_return: false`. The workflow still verifies decisions against its independent evidence and uses the existing rejection packet for repair and verification. Older rejection packets contribute unknown-severity findings. Annotations belong to the private event history. Dashboard exports use aggregate counts.
