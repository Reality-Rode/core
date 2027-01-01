## Summary

RealityRode now notes when a Claude Code, OpenCode or Grok Build chat started with a copy of another one, as it already did for Codex. The newer features were also checked for all four applications. Part of #162. This branch starts from #238 and must be merged after it.

## Changes

- **Inherited history:** the hook adapters see a fork and tell the harness once, when the session is admitted (`admit --inherited-history`). The watchdog then gives the same warning in the session's record as for Codex.
  - Claude Code names a forked chat and a `fork` agent in its hook events.
  - OpenCode marks a forked chat only in its title, such as "Login form (fork #1)".
  - Grok Build names the source in its own file about the chat.
- **Newer features:** `test_every_application.py` runs four of them through each application's own adapter: role choice for a specialist, forbidden edits before a role change, a deleted folder and files that tools write.
- `docs/provider-parity.md` has both results, and one gap less.

## Why

It was not known whether these applications say that history was inherited. They do.

## Subsystem Impact

The shared hook adapter, the session harness and the watchdog.

- A forked session's record can now have the verdict "warn" with the reason "session contains forked or inherited history". Nothing is stopped.
- Ordinary agents start without their parent's history and get no warning.
- An OpenCode fork that got another title before its first message is missed. An ordinary chat whose title ends like "(fork #1)" gets the warning too.
- A Claude Code fork would be missed if its first message were handled before its start. No run showed this.
- No plugin setup needs repeating for this.

## Testing

- The real Claude Code 2.1.358, OpenCode 1.19.6 and Grok Build 1.0.122 ran offline on Linux. Each told a forked chat from an ordinary one, and Claude Code also told a `fork` agent from an ordinary agent.
- 363 tests of the hooks, plugins and watchdog passed. One other can't run as root, which this computer requires.
- The 16 new tests across the four applications passed.
- Not tested: real accounts and models, macOS and the applications' windows.
