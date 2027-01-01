# Provider parity

Which RealityRode features and fixes work in each application, and what is missing. Checked on 31 December 2026 for [#162](https://github.com/Reality-Rode/core/issues/162).

**In short.** The shared parts work everywhere: roles, records, the Git check, the knowledge server and the Studio fixes. Codex now has a plugin that admits and records sessions. It also stops edits that a role does not allow and warns about large sessions. OpenCode and Grok Build have plugins that do the same and measure token use. Each role can be an agent in every application.

## How it was checked

- The real programs ran on Linux with made-up projects and a local stand-in for the model service. No account was used. **Windows, macOS and real models were not tested.**
- Versions: Claude Code 2.1.358, Codex 0.180.0 and OpenCode 1.19.6. Studio's Codex settings were checked with 0.179.0, the only version Studio accepts.
- RealityRode was at `e1df770`, which is `4866f1e` from `main` plus [pull request 167](https://github.com/Reality-Rode/core/pull/167).
- **Run** means the behavior was observed. **Read** means it follows from the code only.

## Working sessions

| Feature or fix | Claude Code | Codex | OpenCode |
| --- | --- | --- | --- |
| Sessions admitted, briefed and recorded without manual commands | **Works.** Run: `test_claude_hook_cli.py` | **Works** with the [plugin](codex.md). Run: `test_codex_plugin_cli.py` | **Works** with the [plugin](opencode.md). Run: `test_opencode_plugin_cli.py` |
| Edits checked against the role before they happen | **Works.** Run: a reviewer's edits left the files unchanged | **Works** with the [plugin](codex.md). Run: `test_codex_plugin_cli.py`. Codex runs the call if the hook times out or can't start | **Works** with the [plugin](opencode.md). Run: `test_opencode_plugin_cli.py`. A failing check stops the call |
| Forbidden edits reported afterwards | **Works.** Run | **Works.** Run: the Git check failed the session, and `apply_patch` counts as an edit | **Works.** Run: the Git check failed the session, and `edit` and `write` count as edits |
| Shell use noted in the record | **Works.** Run | **Works.** Run: `exec_command` is recognized | **Works.** Run: `bash` is recognized |
| A role chosen from the first message ([#161](https://github.com/Reality-Rode/core/issues/161)) | **Works** with pull request 167. Run | **Works** with pull request 167. Run: "Rename the total function" started as the implementer | **Works** with the plugin. Run |
| A later message keeps the role | **Works.** Run | **Works** with the plugin. Run | **Works** with the plugin. Run |
| Each role available as its own agent | **Works.** Run: `test_claude_plugin_cli.py` | **Works** after its [optional setup](codex.md#role-agents). Run: `test_codex_plugin_cli.py` | **Works** with the [plugin](opencode.md), without files. Run: `test_opencode_plugin_cli.py` |
| Token use for each session | **Works** after its optional setup. Run | **Works** inside the RealityRode folder. Run: the tokens and role appeared in the usage report. For a project elsewhere they show as unavailable. See [reasons](#gaps-that-stay-for-now) | **Works** with the [plugin](opencode.md), without extra setup. Run: `test_opencode_plugin_cli.py` |
| Token use for each agent | **Works** after its optional setup. Run | **Works** with the plugin, inside the RealityRode folder. Run: an agent's turn is linked to its own record | **Works** with the plugin. Run |
| Large-session warning during the work | **Works** after its optional setup. Run | **Works** with the [plugin](codex.md), without extra setup. Run: `test_codex_plugin_cli.py` | **Works** with the plugin. Run: one warning at 105,000 tokens |
| Warning only when history was really inherited ([#147](https://github.com/Reality-Rode/core/issues/147)) | **Works** for a forked chat and a `fork` agent, because Claude Code names both. Run: `test_claude_hook_cli.py` | **Works** with [pull request 163](https://github.com/Reality-Rode/core/pull/163), which reports its own runs. Not repeated here | **Works** for a forked chat, which OpenCode marks only in its title. A fork that got another title first is missed. Agents never inherit history. Run: `test_opencode_plugin_cli.py` |
| Chat names and waiting chats on the Projects page | **Works.** Run: `claude_code/test_chat_signals_cli.py` | **Works** with the plugin, except for titles: Codex does not say who wrote one. Run: `codex_cli/test_codex_chat_signals_cli.py` | **Works** with the plugin, except for titles: OpenCode writes them from the first message. Run: `opencode_cli/test_opencode_chat_signals_cli.py` |
| Install, health check, update and removal in one guide | **Works.** Run: `test_claude_plugin_cli.py` | **Works.** Run: the [guide](codex.md)'s commands, on Linux and Windows | **Works.** Run: the [guide](opencode.md)'s commands |
| Project instructions and the workflow skill found | **Works.** Run | **Works.** Run: `AGENTS.md` and the skill reached the model | **Works.** Run: `AGENTS.md` and the skill reached the model |
| Model suggestions that say when a provider has none | **Works.** Run: `anthropic` has suggestions | **Works.** Run: `openai` has suggestions | **Works.** Run: `xai` has suggestions. `google`, `openrouter` and `opencode` report `none` |
| Long handoffs keep the required rules | **Works.** Run | **Works.** Run: with a 20,000-character handoff the rules arrived. Codex cut the middle of the handoff and said so | **Works.** Run: the whole handoff arrived |
| Assigned folders without a final slash ([#142](https://github.com/Reality-Rode/core/issues/142)) | **Works.** Run | **Works.** Run: the shared Git check accepted `src` and reported a file outside it | **Works.** Read: the same shared check |
| Knowledge proposals labelled with the application | **Works.** Read: the plugin passes `--host claude-code` | **Works.** Run with the README setup. Without `--host` the label is `unknown` | **Works.** Run: labelled `opencode` without `--host` |
| Proof that a delegated agent ran | **Missing.** Run: `native_handoff` asks for a Codex turn. See [reasons](#gaps-that-stay-for-now) | **Not tested** in this check | **Missing.** Read: same refusal. See [reasons](#gaps-that-stay-for-now) |
| Managed workflow steps | **Works.** Run: `test_managed_claude_cli.py` | **Not tested** in this check. It needs an account | **Missing.** Run: `--provider opencode` is refused. See [reasons](#gaps-that-stay-for-now) |

### Grok Build

Grok Build was added after this check. It was tested on its own, offline, with version 1.0.122 on Linux. No account or real model was used. Setup is in the [guide](grok-build.md).

| Feature | Grok Build |
| --- | --- |
| Sessions admitted, briefed and recorded without manual commands | **Works** with the plugin. The role's rules arrive with the first tool result, because Grok Build drops text that a hook adds to a message. An answer without a tool call does not have them. Run: `test_grok_plugin_cli.py` |
| Edits checked against the role before they happen | **Works.** A failing check stops the call. Run: `test_grok_plugin_cli.py` |
| A role chosen from the first message and kept | **Works.** Run |
| Agents get their own role and record | **Works.** Run |
| Each role available as its own agent | **Works.** The plugin adds `realityrode:rr-<role>` with the role's model and effort, and without edit tools. Run: `test_grok_plugin_cli.py` |
| Token use | **Works** for each finished reply, for the session and each agent. Grok Build counts an agent in its session's reply too, and RealityRode takes it out there. Run: `test_grok_plugin_cli.py` |
| Large-session warning during the work | **Works.** Run |
| Warning only when history was really inherited | **Works** for a forked chat. Run: `test_grok_plugin_cli.py` |
| Chat names and waiting chats on the Projects page | **Works.** Only a title that you gave the chat is used. Run: `grok_cli/test_grok_chat_signals_cli.py` |
| Knowledge server | **Works.** Run |

### Features added since the first check

Checked on 1 January 2027 at `28e273b`. These features belong to the shared adapter and Git check, so all four applications use the same code. **Run** here means through each application's own adapter with made-up events, in `test_every_application.py`. The real programs were not started for these rows.

| Feature | Claude Code, Codex, OpenCode and Grok Build |
| --- | --- |
| A request for a specialist starts with its role ([#170](https://github.com/Reality-Rode/core/pull/170), [#207](https://github.com/Reality-Rode/core/pull/207), [#216](https://github.com/Reality-Rode/core/pull/216)) | **Works.** Run with the security reviewer |
| Forbidden edits are recorded before a role change ([#218](https://github.com/Reality-Rode/core/pull/218)) | **Works.** Run |
| A session whose folder was deleted is recorded ([#219](https://github.com/Reality-Rode/core/pull/219)) | **Works.** Run |
| Files that an organization lists as written by its tools do not fail a session ([#229](https://github.com/Reality-Rode/core/pull/229)) | **Works.** Run |
| Changes that other sessions recorded are not blamed on this one ([#179](https://github.com/Reality-Rode/core/pull/179)) | **Works.** Read: the same Git check |
| A better role outside the selected workflow is named ([#173](https://github.com/Reality-Rode/core/pull/173)) | **Works.** Read: the same start text |
| Studio sessions in their own Git worktree ([#198](https://github.com/Reality-Rode/core/pull/198)) | **Works.** Read: Studio prepares the folder, whatever application runs in it |

The task files of [#202](https://github.com/Reality-Rode/core/pull/202) are for assistants without a plugin. The token setup check and its repair ([#199](https://github.com/Reality-Rode/core/pull/199), [#200](https://github.com/Reality-Rode/core/pull/200)) exist only for Claude Code, because the others need no setup. The dashboard changes do not depend on the application.

Grok Bot is a different application. It has no hooks, so none of this applies to it.

## Studio drafting

OpenCode is not a Studio connection. [#101](https://github.com/Reality-Rode/core/issues/101) decides whether it becomes one, and [#100](https://github.com/Reality-Rode/core/issues/100) does the same for xAI.

| Fix | Claude Code (automatic) | Codex | Gemini |
| --- | --- | --- | --- |
| A file named with `@` is not read | **Works.** Run: `test_studio_drafting_cli.py` | **Works.** Run with Studio's thread settings: only the name was sent | **Works.** Run with the network call replaced: only the name was sent |
| Other sessions cannot add text to a draft | **Works.** Run: `test_studio_drafting_cli.py` | **Works.** Run: `codex queue` could not reach Studio's temporary thread, but did reach an ordinary one | **Not possible.** Read: a direct request has no session to write to |
| Personal instructions, skills and tools stay out | **Works.** Run | **Works.** Run: planted instructions and a skill stayed out, and no tools were offered | **Not possible.** Read: a direct request loads none |
| Invalid frontmatter is reported as an invalid response | **Works.** Read: the same shared check | **Works.** Run with a stand-in connection | **Works.** Run: `test_studio_connections.py` |
| Managed workflow steps | See above | See above | **Missing.** Run: `--provider gemini` is refused. See [reasons](#gaps-that-stay-for-now) |

Live drafts for every connection belong to [#97](https://github.com/Reality-Rode/core/issues/97).

## Gaps

All nine gaps that the check found are fixed. Their issues are linked in [#162](https://github.com/Reality-Rode/core/issues/162).

### Gaps that stay for now

- **Codex token use in other projects.** `usage.py` reads only the first line of a Codex log from another folder, to leave other work private. Reading more needs the owner's decision.
- **Proof of delegated agents in Claude Code.** Already planned as CC-12 in the [compatibility plan](plans/claude-code-compatibility.md). For OpenCode nothing is planned yet.
- **Managed workflow steps with OpenCode or Gemini.** Each needs an isolation study first, as [Codex](plans/codex-isolation.md) and [Claude Code](plans/claude-isolation.md) had. Nobody has asked for either.

## Keep this page current

Follow the [rule for provider fixes](issue-ownership.md#check-the-other-providers). Update the changed cells with the version and evidence.
