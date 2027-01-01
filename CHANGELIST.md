<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6Wg1FkG42Z7gtEjZVPvqUQ2Mt)_

## Summary

The session gate now also requires a feature. A Claude Code chat in a project that uses the gate can't make changes until its open session names the feature it belongs to. Builds on #268.

## Changes

- An open session without a feature is refused, with two ready-to-run commands: one lists the features, one assigns a feature to the session.
- The suggested `admit` command fills in the chat's last feature, also for its subagents. It says how to name another one, start a new one, or link a review with `--reviews`.
- A check in `_CHANGE_CHECKS` gets a third argument that builds the full command for an action, so its refusal can show a command that runs as is.
- The Claude Code guide and the integration README describe the new step.

## Why

The gate makes each chat start a session, but many sessions without a feature still don't show what one feature cost or which roles worked on it.

## Subsystem Impact

- **Session gate:** projects that already set it up need a feature for each new session. Projects without the gate see no change.
- **Speed:** in a test with 450 records of about 300 KB each, a checked tool call with an open session took about 1.1 seconds. The very first call took 18 seconds, before #268 limited how many records a start reads.
- Not tried in a live Claude Code chat yet.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gedqEUYxLR7qqoMFDq5
