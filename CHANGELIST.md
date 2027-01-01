<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6Wg1FkG42Z7gtEjZVPvqUQ2Mt)_

## Summary

A handoff in Claude Code or Codex now gives the next role's work to a fresh agent with a short brief, instead of changing the role inside the same chat.

## Changes

- The handoff reply names the agent to start and gives its brief: role, feature, task, acceptance criteria, assigned paths, method or guide, and the reviewed session for a review. Details that aren't saved are left out.
- The agent gets its own session, role pack and record for the next step of the same workflow run.
- The chat that handed off can't edit for the next role. Its `role` command takes the work back, and so does a user who names a role. Follow-ups go to the same agent.
- A handoff to an agent needs no approval code, because the chat's own rights stay the same.
- If no agent is installed for the role, the chat continues in place as before and says so.
- When a role changes inside a chat, the session and its run record save the old role, the new role, the cause and the time. Nothing is blocked for it.
- `handoff` accepts `--acceptance` for the checks the next role must meet.
- The project instructions that Studio writes into `AGENTS.md` tell agents to name the feature when they start a session, link reviews with `--reviews`, and add the chat ID in Claude Code. This includes #271.

## Why

When one chat plays several roles, each role also sees the messages and files of the roles before it. A new agent starts with only the context meant for it.

## Subsystem Impact

- **Claude Code and Codex hooks:** a handoff needs the app to start the named agent, because a hook can't open a chat.
- **Studio projects and manual sessions:** these still continue in place. Manual `session_hook handoff` adds the brief to its reply.
- **Codex:** the docs say that a clean context can't be guaranteed for its helper agents.
- **Project instructions:** Studio offers an update for projects that already have them.
- Not tried in a live chat yet.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gedqEUYxLR7qqoMFDq5
