## Summary

Claude Code can run each RealityRode role as its own agent.

## Changes

- The plugin has one agent for each default role, such as `realityrode:rr-reviewer`, with that role's Claude model. Agents of read-only roles have no editing tools.
- `python -m pipeline.claude_agents` generates the files. For an organization it previews them, then writes them to the project. It never changes a file that someone else wrote.
- An agent gets exactly the role in its name. Before, the hook guessed a role from the name. If the role can't be assigned, the agent may not edit.

## Verification

- A test fails when a role changes and its agent file does not.
- A test with the real Claude Code CLI, offline, shows a reviewer agent running on its model with only the reviewer's instructions and no editing tools.
