# Legacy review ledger

The pilot records review assignments and final decisions in the selected checkout and organization. Use the same `--repo` and `--org` as admission. The SQLite file is `<org data_dir>/production/review-ledger.sqlite3`. For the default organization, the data directory is `<checkout>/data`.

Legacy session files and command arguments are operator-managed records. Session and role checks establish the recorded assignment, with the operator responsible for verifying the artifact and its digest. Use a separate admitted session for the author and for the reviewer, both in the same team and with the same explicit `--workflow-run-id`.

## Review a specialist ticket

Specialist tickets have no workflow handoff, so the reviewer names the work at admission. The harness opens the request, fingerprints the files and fills in the identifiers. No shared run ID is needed, and the two tickets can use different workflows of the same team.

1. The author records a passing turn. The reply names the option to use.
2. Admit a separate reviewer session with `--reviews <author-session>`. Give every review of the same job the same `--work-item`, so a correction from a new author session becomes the next round.
3. The reviewer finishes with a verdict. A `passed` or `failed` turn is refused without one, and a return needs at least one finding.

```powershell
python -B -m pipeline.session_hook admit --session settler-reader --task "Assign role-reviewer to review the settler" --auto-role --reviews settler-artist --work-item settler
@{
  decision = "return"
  findings = @(@{ severity = "high"; expected = "Lids touch the eyes"; observed = "A gap shows in the side view" })
} | ConvertTo-Json -Depth 5 | python -B -m pipeline.session_hook record --session settler-reader --actions read_file --outcome passed --review-decision-json -
```

- **Files.** For a specialist ticket, the fingerprint covers the assigned paths and the files changed inside them. Otherwise it covers the changed files, or the assigned folders if Git shows no change. The limits are 5,000 files and 8 GB. Choose different files with `--submission`. Folders that contain links are refused. Work held only in memory has no files, so the fingerprint covers just the author's session and turn.
- **Drafts in a worktree.** The harness looks in the team's project folder first. If none of the assigned folders has files there, it uses the one worktree of the repository that does. It can't tell who saved them, so your instructions name the folder and ask you to confirm the author. For an organization without a Studio project, it uses the checkout the author's session recorded, also for `--submission`. If that checkout can't be found, admission is refused.
- **Choosing the copy.** Admission is refused if several worktrees hold the files, or if the project folder has some assigned folders and a worktree has the others. Name the right files: `--submission ".worktrees/character/ArtSource/Settler/"`. Paths start at the project folder, so copy files there first if their worktree is outside it. If the project folder holds an older copy, the harness uses that one, and your instructions list the other worktrees with files there. To review another copy after you were linked, start a new reviewer session with `--submission`. The first request stays open in triage.
- **No files.** A review is refused if the author's assigned paths hold no files, or if any path you named holds none. A tracked file that the author's last Git check lists as changed can be reviewed as a deletion. A file deleted inside a worktree under the project folder can't be named on its own. After a refusal, run the same admission again once the files are saved.
- **Changes during review.** An acceptance is refused if the files changed after admission. A return is still recorded, because it describes the version that was read.
- **Severity.** Use `high`, `medium`, `low` or `unknown`. Unknown ratings appear in triage.
- **Lost reviewers.** Link a new reviewer session. The abandoned request stays open in triage.
- **Gates.** An organization's own testers and reviewers are matched by role name, such as `role-qa-engineer` or `role-release-reviewer`.

A reviewer ticket recorded without a link still works and appears under `unlinked_reviews` in triage. It supplies no verdict. Earlier reviews are not linked after the fact.

## Open a request at assignment

For the [20-request pilot](review-baseline.md#before-the-first-dispatch), append the independent assignment before dispatch even if registration fails. Preserve the full UTC timestamp and any missing request ID.

Admission, a role handoff and a passing `record` turn can all succeed while the review summary stays empty. The coordinator must run `review-request` before sending the work for review, even for an expected clean approval. Keep the returned request ID, round and timestamp with the submission ID and digest in a private assignment log. Check that `review-triage` shows that ID as open. A plain `record --outcome passed` leaves it open. Only a linked verdict or linked return changes the decision counts.

Run the examples with the pipeline installed from the same checkout that holds the sessions and supplies the dashboard. The examples assume the default organization there. For another organization, use its ID throughout. If you supplied `--repo` at admission, supply it again on each command. A visible turn from a linked worktree does not mean that its review ledger is included.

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

Check for `review_receipt.status` equal to `decided`. A stale digest must fail. For a correction, use a new request ID, submission ID, digest and decision event ID. Keep the original work item and set the parent to the returned submission. Verify the [dashboard counts](metrics.md#check-the-first-real-assignment) before continuing.

## Triage privately

```powershell
python -B -m pipeline.session_hook review-triage --org default
```

The queue includes open or conflicting requests, returns with missing or uncertain ratings, and historical legacy rework without a linked request. Unlinked history retains unknown severity and stays outside review-rate denominators. Triage output is for the local coordinator because it can contain private sanitized finding text.

A coordinator in the same workflow run can cancel an open request or resolve a conflict by selecting a receipt from `conflicting_receipts`. Pipe a JSON object into `review-resolve --session <coordinator-session> --resolution-json -`. Include `request_id`, a unique `event_id`, and `reason`. For a conflict, include `selected_event_id`. The ledger retains the earlier receipts and the coordinator's decision.
