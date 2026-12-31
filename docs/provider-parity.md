# Provider parity

Which RealityRode features and fixes work in each application, and what is missing. Checked on 31 December 2026 for [#162](https://github.com/Reality-Rode/core/issues/162).

**In short.** The shared parts work everywhere: roles, records, the Git check, the knowledge server and the Studio fixes. Codex now has a plugin that admits and records sessions. It also stops edits that a role does not allow. It still lacks role agents. OpenCode has no plugin yet. Both applications offer the hooks to build the rest.

## How it was checked

- The real programs ran on Linux with made-up projects and a local stand-in for the model service. No account was used. **Windows, macOS and real models were not tested.**
- Versions: Claude Code 2.1.358, Codex 0.180.0 and OpenCode 1.19.6. Studio's Codex settings were checked with 0.179.0, the only version Studio accepts.
- RealityRode was at `e1df770`, which is `4866f1e` from `main` plus [pull request 167](https://github.com/Reality-Rode/core/pull/167).
- **Run** means the behavior was observed. **Read** means it follows from the code only.

## Working sessions

| Feature or fix | Claude Code | Codex | OpenCode |
| --- | --- | --- | --- |
| Sessions admitted, briefed and recorded without manual commands | **Works.** Run: `test_claude_hook_cli.py` | **Works** with the [plugin](codex.md). Run: `test_codex_plugin_cli.py` | **Missing.** Run: works only if the agent runs the commands. [Gap 5](#gaps) |
| Edits checked against the role before they happen | **Works.** Run: a reviewer's edits left the files unchanged | **Works** with the [plugin](codex.md). Run: `test_codex_plugin_cli.py`. Codex runs the call if the hook times out or can't start | **Missing.** Run: a reviewer's edit went through and was reported at `record`. [Gap 6](#gaps) |
| Forbidden edits reported afterwards | **Works.** Run | **Works.** Run: the Git check failed the session, and `apply_patch` counts as an edit | **Works.** Run: the Git check failed the session, and `edit` and `write` count as edits |
| Shell use noted in the record | **Works.** Run | **Works.** Run: `exec_command` is recognized | **Works.** Run: `bash` is recognized |
| A role chosen from the first message ([#161](https://github.com/Reality-Rode/core/issues/161)) | **Works** with pull request 167. Run | **Works** with pull request 167. Run: "Rename the total function" started as the implementer | **Works** with pull request 167. Run: `test_edit_requests.py` for `xai`, not inside OpenCode |
| A later message keeps the role | **Works.** Run | **Works** with the plugin. Run | **Missing.** Run: a second `admit` with "Review the diff" changed an implementer to a reviewer. Part of [gap 5](#gaps) |
| Each role available as its own agent | **Works.** Run: `test_claude_plugin_cli.py` | **Missing.** Run: a hand-written agent file ran on its own model. [Gap 3](#gaps) | **Missing.** Run: a hand-written agent file ran without the edit tools. [Gap 7](#gaps) |
| Token use for each session | **Works** after its optional setup. Run | **Works** inside the RealityRode folder. Run: the tokens and role appeared in the usage report. For a project elsewhere they show as unavailable. See [reasons](#gaps-that-stay-for-now) | **Missing.** Run: shown as unavailable, not zero. [Gap 8](#gaps) |
| Token use for each agent | **Works** after its optional setup. Run | **Works** with the plugin, inside the RealityRode folder. Run: an agent's turn is linked to its own record | **Missing.** Part of [gap 8](#gaps) |
| Large-session warning during the work | **Works** after its optional setup. Run | **Missing.** Run: at 160,000 tokens the warning came only after `record`. [Gap 4](#gaps) | **Missing.** Run: no warning at 160,000 tokens. Part of [gap 8](#gaps) |
| Warning only when history was really inherited ([#147](https://github.com/Reality-Rode/core/issues/147)) | **Missing.** Read: `meter_telemetry` never reports inherited history for Claude Code. See [reasons](#gaps-that-stay-for-now) | **Works** with [pull request 163](https://github.com/Reality-Rode/core/pull/163), which reports its own runs. Not repeated here | **Not possible** until token use is read |
| Chat names and waiting chats on the Projects page | **Works.** Run: `test_chat_signals_cli.py` | **Missing.** Read: the adapter leaves these out | **Missing.** Read: there is no plugin |
| Install, health check, update and removal in one guide | **Works.** Run: `test_claude_plugin_cli.py` | **Works.** Run: the [guide](codex.md)'s commands, on Linux and Windows | **Missing.** Read: the README covers only the knowledge server. Part of [gap 5](#gaps) |
| Project instructions and the workflow skill found | **Works.** Run | **Works.** Run: `AGENTS.md` and the skill reached the model | **Works.** Run: `AGENTS.md` and the skill reached the model |
| Model suggestions that say when a provider has none | **Works.** Run: `anthropic` has suggestions | **Works.** Run: `openai` has suggestions | **Works.** Run: `xai` has suggestions. `google`, `openrouter` and `opencode` report `none` |
| Long handoffs keep the required rules | **Works.** Run | **Works.** Run: with a 20,000-character handoff the rules arrived. Codex cut the middle of the handoff and said so | **Works.** Run: the whole handoff arrived |
| Assigned folders without a final slash ([#142](https://github.com/Reality-Rode/core/issues/142)) | **Works.** Run | **Works.** Run: the shared Git check accepted `src` and reported a file outside it | **Works.** Read: the same shared check |
| Knowledge proposals labelled with the application | **Works.** Read: the plugin passes `--host claude-code` | **Works.** Run with the README setup. Without `--host` the label is `unknown` | **Works.** Run: labelled `opencode` without `--host` |
| Proof that a delegated agent ran | **Missing.** Run: `native_handoff` asks for a Codex turn. See [reasons](#gaps-that-stay-for-now) | **Not tested** in this check | **Missing.** Read: same refusal. See [reasons](#gaps-that-stay-for-now) |
| Managed workflow steps | **Works.** Run: `test_managed_claude_cli.py` | **Not tested** in this check. It needs an account | **Missing.** Run: `--provider opencode` is refused. See [reasons](#gaps-that-stay-for-now) |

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

Each row has its own issue. Gaps 1, 2 and 9 are fixed: the Codex plugin admits and records sessions and checks edits, and Codex's shell tool is recognized.

| # | Issue | Priority | What the check showed |
| --- | --- | --- | --- |
| 3 | [Offer each role as a Codex agent](https://github.com/Reality-Rode/core/issues/183) | P2 | An agent file sets the model and instructions. The [Codex guide](https://learn.chatgpt.com/docs/agent-configuration/subagents.md) lists no setting that removes only the edit tools, so read-only roles rely on the edit check |
| 4 | [Warn about a large Codex session during the work](https://github.com/Reality-Rode/core/issues/184) | P2 | The size is already in Codex's log. Only the timing is missing. Extends the Codex plugin |
| 5 | [Admit, brief and record OpenCode sessions from a plugin, with a setup guide](https://github.com/Reality-Rode/core/issues/185) | P2 | A plugin saw new sessions, prompts, tools and idle sessions, and added text to the system prompt |
| 6 | [Stop OpenCode edits that a role does not allow](https://github.com/Reality-Rode/core/issues/186) | P2 | An error thrown by the plugin blocked a file write and a shell write |
| 7 | [Offer each role as an OpenCode agent](https://github.com/Reality-Rode/core/issues/187) | P3 | `edit: deny` removed the edit and write tools. The shell stayed, so gap 6 is still needed |
| 8 | [Show OpenCode token use and warn about large sessions](https://github.com/Reality-Rode/core/issues/188) | P3 | The plugin received token counts with each reply, including an agent's |

### Gaps that stay for now

- **Codex token use in other projects.** `usage.py` reads only the first line of a Codex log from another folder, to leave other work private. Reading more needs the owner's decision.
- **Inherited history in Claude Code.** It is not known whether Claude Code tells a hook that an agent started with its parent's history. Check that before proposing work.
- **Proof of delegated agents in Claude Code.** Already planned as CC-12 in the [compatibility plan](plans/claude-code-compatibility.md). For OpenCode it depends on gaps 5 and 8.
- **Managed workflow steps with OpenCode or Gemini.** Each needs an isolation study first, as [Codex](plans/codex-isolation.md) and [Claude Code](plans/claude-isolation.md) had. Nobody has asked for either.

## Keep this page current

Follow the [rule for provider fixes](issue-ownership.md#check-the-other-providers). Update the changed cells with the version and evidence.
