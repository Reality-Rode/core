# Fix missing token usage handling in workflow and economics

## Summary

Turns recorded outside Codex (for example Grok Bot) have no token receipt. They were scored as failed at 0% with fault `missing-usage`, and `handoff` refused to advance, so finished workflows stayed "in progress". Missing token telemetry is now a non-fatal "unavailable" state, and the Economics tab shows unmeasured sessions as Unavailable.

## Changes

- [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/packages/pipeline/src/pipeline/session_hook.py#L1469-L1542) — `record` no longer fails a compliant turn or adds `missing-usage` when usage is unavailable; it records `usage_status: "unavailable"` and the note "Token usage unavailable".
- [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/packages/pipeline/src/pipeline/session_hook.py#L1169-L1171) — `handoff` and the completion hook no longer refuse sessions whose token receipt is unavailable.
- [`packages/pipeline/src/pipeline/session_hook.py`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/packages/pipeline/src/pipeline/session_hook.py#L1768-L1772) — CLI output flags unavailable usage without turning the command result into an error.
- [`packages/pipeline/src/pipeline/dashboard_export.py`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/packages/pipeline/src/pipeline/dashboard_export.py#L165-L192) — Export re-scores legacy rows that failed only because of `missing-usage`, leaving real failures failed.
- [`packages/pipeline/src/pipeline/usage.py`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/packages/pipeline/src/pipeline/usage.py#L99-L109) — Usage collection reads harness sessions from the primary checkout and linked worktrees.
- [`packages/pipeline/src/pipeline/usage.py`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/packages/pipeline/src/pipeline/usage.py#L189-L201) — Sessions with unavailable token telemetry are emitted as explicit `status: "unavailable"` rows with null usage and cost.
- [`dashboard/src/components/TokenLedger.tsx`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/dashboard/src/components/TokenLedger.tsx#L36-L78) — Economics usage breakdown shows Unavailable for unmeasured sessions, counts them, and states that totals and cost cover measured runs only.
- [`dashboard/src/pages/Economics.tsx`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/dashboard/src/pages/Economics.tsx#L124-L126) — Recent work labels unmeasured direct sessions as "token usage Unavailable".
- [`packages/pipeline/tests/test_usage.py`](https://github.com/Reality-Rode/core/blob/1302ec846c93dba486c86f698ac1226c05ebc3d9/packages/pipeline/tests/test_usage.py#L25-L95) — Covers unavailable and available receipts, real failures staying failed, legacy re-scoring, and unmeasured worktree sessions.

## Why

Missing telemetry is not evidence of failed work. Treating it as a failure hid valid results and blocked workflow handoffs.

## Subsystem Impact

- Session pipeline: scoring, handoff, completion hook, and CLI exit status for unmetered turns.
- Dashboard export: workflow turn status and `usage.json`.
- Dashboard Economics tab: usage breakdown and recent work.

## Verification

- `pytest packages/knowledge/tests packages/pipeline/tests`: 329 passed.
- `npm run build` (includes `tsc --noEmit`) and `tsc --noEmit`: passed.

