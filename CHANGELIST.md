## Summary

Grok Build gets role agents and shows its token use. RealityRode notes when a chat started as a copy of another one. A proposal's preview has no false alarm any more, and a chat's name is no longer lost on a busy computer. Part of #162. This combines #238, #239, #246 and #247.

## Changes

- **Grok Build, role agents:** the plugin has an agent for each active role, such as `realityrode:rr-reviewer`, with the role's suggested model and effort. Roles that must not edit get no edit tools. A role that can't become an agent is left out with a message.
- **Grok Build, token use:** the usage report counts each session and agent once, from the counts that Grok Build saves itself. Replies that a forked chat repeats are left out.
- **Inherited history:** the hooks of Claude Code, OpenCode and Grok Build see a forked chat and tell the harness when the session is admitted (`admit --inherited-history`). The session's record then has the same warning as for Codex.
- **Newer features:** `test_every_application.py` runs four of them through each application's own adapter: role choice for a specialist, forbidden edits before a role change, a deleted folder and files that tools write.
- **Preview of a proposal:** it tests only the organization's active roles and the proposed role, as the dashboard does.
- **Chat names:** `chat_signals.py` waits up to 5 seconds for its turn to save a name, not 1.
- The guides and `docs/provider-parity.md` have the new results.

## Why

These were the last gaps of the provider check that need no account. The preview counted a check for a workflow that the game studio template leaves out on purpose. Two updates to a chat's name at the same moment lost one of them once in 40 runs on a busy Windows computer.

## Subsystem Impact

The Grok Build plugin, the shared hook adapter, the harness, the watchdog, the usage report, Studio's proposals and the Projects page.

- **Repeat the setup of the Grok Build plugin after the update** to get its role agents. Everything else works without it. The other plugins need no new setup.
- A forked session's record can have the verdict "warn". Nothing is stopped.
- Only counts, the model's name and the time are kept of Grok Build's use. Its cost stays empty, because RealityRode has no price list for Grok models. The last reply shows after the next message.
- If an account does not have a role's model, Grok Build uses the session's model and says nothing.
- An OpenCode fork that got another title before its first message is missed. An ordinary chat whose title ends like "(fork #1)" gets the warning too.
- A Claude Code fork would be missed if its first message were handled before its start. No run showed this.
- A preview can miss a failure in a role that the organization doesn't use.

## Testing

- The real Claude Code, OpenCode, Grok Build and Codex ran offline on Linux. New tests cover role agents, token use, forks, the preview and a held lock.
- Each part had an independent review on Windows. Its findings are fixed, or listed above. One is left: a routed session with copied history gets no warning.
- Not tested: real accounts and models, macOS and the applications' windows.
