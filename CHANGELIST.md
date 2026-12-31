## Summary

OpenCode sessions now show their token use and get a warning when they grow too large. Closes [#188](https://github.com/Reality-Rode/core/issues/188). Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`integrations/opencode/realityrode.js:L70`](https://github.com/Reality-Rode/core/blob/feat/opencode-usage/integrations/opencode/realityrode.js#L70) passes the token counts of each finished reply to the hook adapter, and tells it about a compaction.
- [`packages/pipeline/src/pipeline/claude_usage.py:L121`](https://github.com/Reality-Rode/core/blob/feat/opencode-usage/packages/pipeline/src/pipeline/claude_usage.py#L121) saves them in the form it already uses for Claude Code, in a separate `opencode-usage` folder. The usage report and the watchdog then read both.
- [`packages/pipeline/src/pipeline/opencode_hook.py:L31`](https://github.com/Reality-Rode/core/blob/feat/opencode-usage/packages/pipeline/src/pipeline/opencode_hook.py#L31) uses the shared size check.
- [`docs/opencode.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-usage/docs/opencode.md#L1) and [`docs/provider-parity.md:L1`](https://github.com/Reality-Rode/core/blob/feat/opencode-usage/docs/provider-parity.md#L1) are updated.

## Why

OpenCode sessions showed token use as unavailable, and nothing warned about a large one.

## Subsystem Impact

- Only counts, the model, the provider and the time are saved. No message text is read.
- The warning can come one call late, because OpenCode reports a reply's size after its calls.
- Claude Code's files and rows are unchanged.

## Verification

- OpenCode 1.19.6 with scripted replies and known counts: a session with an agent matched hand-worked totals with cached and reasoning tokens. Missing counts showed as unavailable. A large session got one warning, and a compaction cleared it.
- Unit tests: a repeated reply counts once, and replies with missing counts are left out.
- Not tested: a real model, an account or a Mac.
