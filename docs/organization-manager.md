# Organization Manager

Open **Studio** in any organization or team and choose **Draft with Agent** under **Organization Manager**. Choose a role, policy or workflow and describe the change. For example, ask for a playtest policy that records the build number and steps to reproduce each problem.

Review the draft, preview it and stage it. Open **Organization proposals** to review and approve the change. Drafting alone leaves your active setup unchanged.

This built-in role is available in existing and new organizations, including the default organization. It works separately from your team roster and delivery steps. No role import or workflow change is needed. Read-only views cannot start drafts.

## From a project chat

You can say “Start as the Organizational Manager role” even in a folder with no assigned team. The manager can help you plan a team and draft roles, policies or workflows in the chat. You do not need a Git repository for this. The chat cannot inspect team definitions or submit proposals.

To work with an existing team, use Studio or start a new chat in the team’s assigned external project folder. For example, ask “Organization Manager, draft a playtest policy for our studio.” The `organization-management` workflow checks the current project and team before allowing proposals. Assigning a folder later does not grant access to an existing chat.

## Choose a provider for a kind of work

Tell the Organization Manager which provider should do a kind of work, for example “Organization Manager, send Grok the code reviews and small coding jobs.” It names the roles that this affects, asks about anything unclear, and stages one proposal for each role. Nothing changes until you approve them in Studio.

The decision is saved in the role:

```yaml
provider_preferences:
  - use: [xai/grok-4.7#high, anthropic]
    max_files: 3
    reason: Small jobs cost less there
    decided: 2026-12-31
  - use: [anthropic]
```

| Field | Meaning |
| --- | --- |
| `use` | The preferred provider, then the allowed alternatives. Write `xai`, `xai/grok-4.7` or `xai/grok-4.7#high`. Without a model, the role's `model_hints` still apply. Known providers are `anthropic`, `google`, `openai`, `opencode`, `openrouter` and `xai`. |
| `max_files` | Only for jobs with at most this many assigned files. Without it, the rule fits every job. |
| `require` | `true` refuses other providers. By default they only cause a warning. |
| `reason`, `decided` | Why and when you decided this. The reason is one line and cannot contain `---`. |

The first rule that fits applies. If a job has no assigned files, or has an assigned folder, its size is not known. A rule with `max_files` is then only mentioned.

**What happens.** When a role starts, by admission, handoff, role change or rework, its session is told if it runs on another provider. A session also learns which other roles in its workflow belong elsewhere. Each record shows the preferred provider, the one used and the model if the application reported it. Otherwise the model is unknown. A change applies from the next task or step.

**Exceptions.** To allow a required role on another provider, start the work with `--provider-exception "<reason>"`. In Claude Code or Codex, tell the session that you allow it when it changes role, hands off or starts a new task. It adds the same option to its command. That covers only this step. An agent that the session starts is still checked for its own role. To allow the first message of a chat, set `REALITY_RODE_PROVIDER_EXCEPTION` to the reason before you start the application. That allows **every** role in it until you restart it without the variable. The reason is recorded.

**Managed workflow runs.** `workflow preview` lists what the owner prefers for each role. `workflow dispatch` checks the step before it starts a provider. Another provider or model is a warning in the result. With `require: true`, another provider is refused and no attempt is used. An allowed exception works as above. `workflow inspect` shows the saved result of each step. A managed step runs only on Codex (`openai`) or Claude Code (`anthropic`), and a retry keeps the provider of its step. An offline `mock` step names no provider, so it is not checked. Studio shows only the code `REFUSE_PROVIDER_PREFERENCE` and has no field for an exception, so dispatch such a step from the command line.

**Limits**
- RealityRode can't see whether a provider is set up or has usage left. Use the next allowed alternative yourself. It is recorded as an alternative.
- An exception is a note, not a security check. Anyone who can run the command can give one.
- A preference never changes what a role may do.
