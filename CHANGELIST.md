<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Roles with long required policies now reach a Codex session whole. Before, RealityRode refused them with "The role and its required policies are too long to add to the conversation", so 5 of RTS Studio's 14 roles could not be used in Codex.

**The Codex plugin's setup must be repeated after this change, and its hooks trusted again.** GPT-6.3 Astra wrote the code, and Claude reviewed it.

## Changes

- The hooks that add the role (`SessionStart`, `UserPromptSubmit`, `SubagentStart`) turn off Codex's own limit on hook text and pass `--full-context`. Their timeout is 180 seconds instead of 60, because starting a chat in a large project can take long.
- With that option, RealityRode sends up to 36,000 bytes. The commands `role`, `handoff` and `new-task` have the same limit, and the session notes tell Codex to let them print that much.
- A plugin installed before this change keeps the old limit. Its error now says to repeat the setup.
- `docs/codex.md` tells you to repeat the setup.

## Why

The old limit was 16,500 characters. RTS Studio's producer role needs about 18,400 and its project manager about 25,700, before the session notes. Required policies are never shortened, so a higher limit is the only safe way to deliver them. Codex allows its models about 40,000 bytes of command output, so 36,000 also fits there.

Checks on Linux: 351 hook tests passed and 3 were skipped. All 25 tests in the real Codex 0.180.0 passed, including a new one with a policy of 26,000 characters on the first message and after a role change. Installing the plugin again also replaced Codex's own copy, although the version number is the same.

## Subsystem Impact

- **Codex:** changed as described. Repeat steps 2 to 4 of the Codex guide.
- **Claude Code, Grok Build, OpenCode:** no change in behavior. Their limits stay the same.
- **Dashboard, records and Studio:** not affected.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
