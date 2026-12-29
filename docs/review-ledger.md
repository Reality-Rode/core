# Legacy review ledger

The pilot records review assignments and final decisions in the selected checkout and organization. Use the same `--repo` and `--org` as admission. The SQLite file is `<org data_dir>/production/review-ledger.sqlite3`. For the default organization, the data directory is `<checkout>/data`.

Legacy session files and command arguments are operator-managed records. Session and role checks establish the recorded assignment, with the operator responsible for verifying the artifact and its digest. Use a separate admitted session for the author and for the reviewer, both in the same team and with the same explicit `--workflow-run-id`.

## Open a request at assignment

Hash the exact immutable submission bytes that the reviewer will receive. Use an item ID that persists across corrections and a submission ID for each revision. For a resubmission at the same gate, use the previous submission ID as `parent_submission_id`. The ledger assigns the next round. Use one of `test`, `review`, or `security-review` for the gate.

In PowerShell, pipe the approved request JSON to the session hook. Use the installed Python and package paths for this checkout.

```powershell
$digest = (Get-FileHash -Algorithm SHA256 .\submission.patch).Hash.ToLowerInvariant()
@{
  request_id = "save-review-1"
  work_item_id = "save"
  gate = "review"
  submission_id = "save-v1"
  submission_digest = $digest
  brief_revision = "save-brief-v1"
  criteria = @(
    @{ criterion_id = "save-once"; importance = "critical"; expected = "A second click while pending creates no second write" }
  )
} | ConvertTo-Json -Depth 5 | python -B -m pipeline.session_hook review-request --org default --session save-author --reviewer-session save-reviewer --request-json -
```

Use `importance` values `critical`, `required`, and `optional`. An optional `input_ref` points to approved immutable task inputs. Use opaque IDs for references. Mark practice requests with `environment` set to `drill`, `synthetic`, `control`, or `experiment`. Admission tags also identify experiment requests.

## Record a verdict

Use `accept` if the work can proceed and `return` if the author must resubmit. Rehash the reviewed bytes and supply that digest. The turn's `--outcome` describes the reviewer's own verification. The verdict describes the submission. For a clean acceptance, omit findings. For advisory findings on an acceptance, set `caused_return` to false.

```powershell
@{
  event_id = "save-review-1-verdict"
  request_id = "save-review-1"
  submission_digest = $digest
  decision = "return"
  repair_destination = "role-implementer"
  findings = @(
    @{
      finding_id = "save-once-finding"
      criterion_id = "save-once"
      category = "behavior"
      severity = "high"
      caused_return = $true
      observed = "Two writes after the second click"
    }
  )
} | ConvertTo-Json -Depth 5 | python -B -m pipeline.session_hook record --org default --session save-reviewer --actions read_file --outcome passed --review-decision-json -
```

A finding names an assigned `criterion_id` or an explicit `optional_item`. The criterion supplies the default `expected` value. Include `expected` for optional items and `observed` for all findings. Use `high`, `medium`, `low`, or `unknown`. Confirmed critical misses have a high severity floor. Use `disputed` for disputed ratings and `source_severity` to retain the original label. Use short sanitized descriptions and opaque evidence IDs. Optional opaque ASCII IDs `failure_mechanism` and `fixture_version` identify occurrences of the same failure mechanism on the same fixture revision for case harvesting. Keep prompts, raw artifacts and secrets out of these commands.

For a legacy rework transition, pass the same request ID and digest. The transition can finalize a return on its own, with findings pending, or complete an already recorded return. Keep the handoff reason short and suitable for the legacy role history.

```powershell
python -B -m pipeline.session_hook rework --org default --session save-reviewer --reason "Repair the failed Save criterion" --review-request-id save-review-1 --submission-digest $digest
```

Retry an interrupted record or rework with the identical command. A record retry restores any missing turn telemetry for the saved verdict. The saved receipt can finish the ledger write without repeating the transition. Reusing an event ID with a different receipt fails. Separate contradictory decisions are retained as conflicts for private triage.

## Triage privately

```powershell
python -B -m pipeline.session_hook review-triage --org default
```

The queue includes open or conflicting requests, returns with missing or uncertain ratings, and historical legacy rework without a linked request. Unlinked history retains unknown severity and stays outside review-rate denominators. Triage output is for the local coordinator because it can contain private sanitized finding text.

A coordinator in the same workflow run can cancel an open request or resolve a conflict by selecting a receipt from `conflicting_receipts`. Pipe a JSON object into `review-resolve --session <coordinator-session> --resolution-json -`. Include `request_id`, a unique `event_id`, and `reason`. For a conflict, include `selected_event_id`. The ledger retains the earlier receipts and the coordinator's decision.
