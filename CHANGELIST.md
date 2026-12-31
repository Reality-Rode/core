## Summary

Record every verdict on specialist work against the author's session, with what was wrong.

## Changes

- [`packages/pipeline/src/pipeline/review_links.py`](https://github.com/Reality-Rode/core/blob/feat/record-every-return/packages/pipeline/src/pipeline/review_links.py) connects a reviewer to one author session, fingerprints the submitted files, continues returned work as the next round and fills in the ledger's identifiers.
- [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/feat/record-every-return/packages/pipeline/src/pipeline/session_hook.py) adds `--reviews`, `--work-item` and `--submission` to `admit`. A linked reviewer cannot record a passed or failed turn without a verdict.
- [`packages/pipeline/src/pipeline/review_events.py`](https://github.com/Reality-Rode/core/blob/feat/record-every-return/packages/pipeline/src/pipeline/review_events.py) recognizes an organization's own testers and reviewers by role name, returns both sessions with each review and lists unlinked reviews in triage.
- [`packages/pipeline/tests/test_review_links.py`](https://github.com/Reality-Rode/core/blob/feat/record-every-return/packages/pipeline/tests/test_review_links.py) covers returns, corrections, retries, lost reviewers, edited files and refused links. [`docs/review-ledger.md`](https://github.com/Reality-Rode/core/blob/feat/record-every-return/docs/review-ledger.md#review-a-specialist-ticket) explains the steps.

## Why

A failed review of a specialist ticket was saved without naming whose work came back or what was wrong. The ledger already held that information, but it required a shared run ID, one workflow and several hand-written identifiers, so specialist reviews never reached it. Scoring how well a role works depends on these records.

**Please check this choice.** If files change during a review, an acceptance is refused but a return is still recorded. A return describes the version that was read. An acceptance would cover files nobody reviewed.

## Subsystem Impact

Legacy session admission and recording, and the review ledger. Managed reviews, permissions and existing `review-request`, `handoff` and `rework` commands are unchanged. Earlier reviews are not linked after the fact. A reviewer admitted without `--reviews` can still record, and appears in triage as unlinked.

## Verification

- The pipeline test suite passes, including 15 new tests.
- The new tests use an artist and a reviewer on separate tickets from different workflows with no run ID, which is the case that was being lost.
- A full return was also run through the command line in a disposable copy of the default organization.
- Not yet tried on a live review. The new tests have not run on Windows.
