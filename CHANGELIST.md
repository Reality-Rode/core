## Summary

Grok Build gets one agent for each role, and its token use shows in the usage report. Part of #162. This branch starts from #237 and must be merged after it.

## Changes

- **Role agents:** the Grok Build plugin now has an agent for each active role, such as `realityrode:rr-reviewer`, with the role's suggested model and effort. Roles that must not edit get no edit tools.
- **Token use:** `grok_hook.py` copies the counts that Grok Build saves for each finished reply into `grok-usage` in the data folder. `claude_usage.py` puts them in the same report as the other applications.
- Grok Build adds an agent's use to its session's reply. RealityRode takes it out there, so nothing counts twice, also when an agent's file is gone or half written later. If it can't be told apart, it stays with the session.
- A forked chat repeats the earlier replies of its source. Those are left out.
- The check (`/realityrode:check`) says when the roles changed since the plugin was set up.
- The guide and `docs/provider-parity.md` have the new results.

## Why

These were the last two features marked as missing for Grok Build.

## Subsystem Impact

The Grok Build plugin and the usage report.

- **Repeat the setup of the Grok Build plugin after the update.** Without it there are no role agents. Token use works without it.
- A role that can't become an agent, for example because of an unknown effort, is left out with a message. The other agents and the safety hooks are still set up.
- Only counts, the model's name and the time are kept, no text.
- The last reply of an open chat shows after the next message, because Grok Build saves its counts after the last hook.
- The cost stays empty, because RealityRode has no price list for Grok models. An organization can add its own prices.
- If an account does not have a role's model, Grok Build uses the session's model and says nothing.

## Testing

- New tests run the real Grok Build 1.0.122 offline. A role agent got its role, model, effort and no edit tools, and the use of the session, its agent and a fork was counted once.
- 135 tests for Grok Build, OpenCode, Claude Code's usage, the report and the role agents passed on Linux.
- Not tested: a real account or model, the terminal window, the desktop app and macOS.
