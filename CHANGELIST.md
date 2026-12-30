## Summary

Claude Code sessions can show their token use and an estimated price, and warn when a conversation grows too large.

## Changes

- `claude_usage.py` and `claude_receiver.py` add an optional receiver on `127.0.0.1` for Claude Code's telemetry. It keeps token counts, model, session, agent and time, and drops everything else. The first can also save the totals of a `claude -p` run.
- The usage ledger gives each task, subagent and model its own row. Each request counts once.
- Cached tokens count as part of the input, as they do for Codex. Prices now include 5-minute and 1-hour cache writes. The cost stays unknown when a price is missing or a long prompt has a higher one.
- `claude_hook.py` passes the latest request's size to the watchdog and reports a new warning to Claude and the user. Compacting the conversation clears it.
- The dashboard shows cache writes, and "Not reported" for unknown reasoning tokens.
- [Guide](docs/claude-usage.md).

## Verification

- Unit tests compare cached input, cache writes, two models and a subagent with hand-worked totals. They also cover repeated reports, missing telemetry, refused input and the watchdog warning.
- Tests with the real Claude Code CLI, offline, show that its telemetry and its own result agree, and that the warning reaches Claude during a task.
- Existing Codex usage, price and watchdog tests pass.
