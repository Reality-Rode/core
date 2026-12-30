## Summary

Agents can offer a local draft about a possible Reality Rode defect, and the customer can edit or dismiss it in the dashboard. The feature is off by default and cannot send anything.

## Changes

- `propose_bug_report` appears on the knowledge server only when `RR_BUG_REPORT_DRAFTS=1`. It posts once to the dashboard on `127.0.0.1` and never reports a draft without confirmation.
- The dashboard keeps drafts in memory, groups similar observations from one task, remembers dismissals and discards unanswered drafts after 24 hours.
- Text that looks private is refused when an agent proposes it and again when the customer edits it.
- A notice opens the review, with edit, cancel and dismiss. There is no send route, signing key or enrollment.
- `docs/bug-report-drafts.md` explains setup and limits.

## Verification

- Dashboard tests cover default off, access, grouping, dismissal, expiry, edits and private text. One runs the whole flow with connections, processes and file writes blocked.
- Python tests cover the off state, local-only delivery, redirects and unconfirmed replies.
- A browser run used the real agent tool with the real dashboard: propose, review, blocked edit, cancel, save, dismiss and repeat.
