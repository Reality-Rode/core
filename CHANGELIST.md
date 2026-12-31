## Summary

Codex and its user are now warned about a large session while the work goes on. Closes [#184](https://github.com/Reality-Rode/core/issues/184). Refs [#162](https://github.com/Reality-Rode/core/issues/162).

## Changes

- [`packages/pipeline/src/pipeline/codex_hook.py:L268`](https://github.com/Reality-Rode/core/blob/feat/codex-size-warning/packages/pipeline/src/pipeline/codex_hook.py#L268) reads the last size from the end of Codex's own log after each call.
- [`packages/pipeline/src/pipeline/claude_hook.py:L409`](https://github.com/Reality-Rode/core/blob/feat/codex-size-warning/packages/pipeline/src/pipeline/claude_hook.py#L409) lets each adapter supply that size. Each reason for a warning is now told once, also in Claude Code. Before, a second reason of the same severity was not told.
- [`docs/codex.md:L47`](https://github.com/Reality-Rode/core/blob/feat/codex-size-warning/docs/codex.md#L47) and [`docs/provider-parity.md:L27`](https://github.com/Reality-Rode/core/blob/feat/codex-size-warning/docs/provider-parity.md#L27) are updated.

## Why

At 160,000 tokens the warning came only after a turn or the whole task had ended.

## Subsystem Impact

- One warning at each limit, by default 100,000 and 150,000 tokens. Compacting clears it. Without a size there is no warning.
- It needs no extra setup and works in every project. It reads only the log of the session or agent that the hook runs for.
- A warning can come one call late, because Codex can start a call before it saves the size.

## Verification

- Codex 0.180.0 with scripted replies: both limits, and a compaction.
- Unit tests: no log, a size from before a compaction, an agent's own log and a cut line.
- Not tested: a real model or account.
