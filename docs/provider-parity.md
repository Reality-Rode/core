# Provider parity

[Issue #162](https://github.com/Reality-Rode/core/issues/162) tracks behavior across hosts. On the shared baseline `06235f5`, **all four adapters accepted a request to switch Studio workflows while keeping the original workflow**. The role stayed the same, so the success message was misleading. [Issue #280](https://github.com/Reality-Rode/core/issues/280) tracks the fix.

## Workflow switch reproduction

On 2 January 2027 UTC, a disposable Windows test called each adapter's `harness` method in process. The version here is the RealityRode Git revision. These checks exercise the adapter and the session handler without launching a CLI, a model or a live organization.

| Case and revision | Claude Code | Codex | OpenCode | Grok Build |
| --- | --- | --- | --- | --- |
| Keep the same role and workflow at `06235f5` | Works · Producer | Works · Producer | Works · Producer | Works · Producer |
| Reject a different workflow at `06235f5` | Missing · false success | Missing · false success | Missing · false success | Missing · false success |
| Reject a different workflow at [#284](https://github.com/Reality-Rode/core/pull/284) `a26d272` | Works · refused | Works · refused | Works · refused | Works · refused |
| Repeat with [#279](https://github.com/Reality-Rode/core/pull/279) `fdfbd81` included | Works · refused | Works · refused | Works · refused | Works · refused |
| Give instructions for the calling host at `a26d272` | Missing · points to Codex | Works · names the Codex command | Missing · points to Codex | Missing · points to Codex |
| Reject a different workflow at `7f61e18`, alone and with `fdfbd81` | Works · refused | Works · refused | Works · refused | Works · refused |
| Explain recovery at `7f61e18` without directing other hosts to Codex | Works · neutral | Works · neutral | Works · neutral | Works · neutral |
| Keep Core and Web separate at `fdfbd81`, alone and with `7f61e18` | Works · both routes | Works · both routes | Works · both routes | Works · both routes |

The candidate results apply to the listed revisions. [#280](https://github.com/Reality-Rode/core/issues/280) also covers the recovery instructions. The combined checkout at `7f61e18` with `fdfbd81` passed all 17 cases in `test_codex_local_workflow.py`, `test_team_repositories.py` and `test_team_directories.py`.

### Repeat the check

1. Use the temporary harness and `_artist_org` from [test_team_admission.py](../packages/pipeline/tests/test_team_admission.py). Add a second session workflow named `art-delivery` to the art team with the first two roles of `game-delivery`. Assign the disposable Git project to that team.
2. In a fresh fixture for each of `claude_hook`, `codex_hook`, `opencode_hook` and `grok_hook`, use the adapter to admit a synthetic session with `--workflow game-delivery --auto-role` and the task “Plan a studio feature”. Verify the saved workflow and `role-producer`.
3. Call `switch` with the same session, project, role and workflow. Expect success. Change only the requested workflow to `art-delivery` and repeat. Compare the response with the stored role and workflow after each call.
4. All revisions kept the original assignment. On the baseline, the second response said `ok=true` and returned `game-delivery`. On both routing candidates it returned `REFUSE_WORKFLOW_SWITCH`. A successful refusal test requires both the error and the unchanged record.
5. For the two-repository check, use the standard organization from [test_team_repositories.py](https://github.com/Reality-Rode/core/blob/fdfbd8126e94ede40b58d64dae0b92f3cca67060/packages/pipeline/tests/test_team_repositories.py). For each adapter, admit from the Core workspace parent and from a linked worktree. Pair each with a Web session. Check the selected team, workflow, role and Git root before and after a same-workflow switch and a refused attempt to use the other team's workflow. Game studios retain their single target repository.

## Host evidence

The versions in the next two tables apply to the historical checks. The earlier CLI checks used synthetic Linux projects with a local stand-in for the model service. The original comparison of the first three hosts used `e1df770` including [#167](https://github.com/Reality-Rode/core/pull/167). Grok Build was added later. **Run** records observed behavior and **Read** records source inspection. The Windows adapter check above does not refresh the historical CLI results.

The offline suites live under [pipeline tests](../packages/pipeline/tests). The default evidence for a run in each column is its plugin suite, unless the cell names a separate check.

- Claude Code uses `claude_code/test_claude_plugin_cli.py` and `test_claude_hook_cli.py`.
- Codex uses `codex_cli/test_codex_plugin_cli.py`.
- OpenCode uses `opencode_cli/test_opencode_plugin_cli.py`.
- Grok Build uses `grok_cli/test_grok_plugin_cli.py`. Grok Bot has no hook interface and is outside this comparison.

## Working sessions

### 0.3.2 candidate

| Check | Codex | Other adapters |
| --- | --- | --- |
| First assignment after setup and requests for advice or delegation | Synthetic hook events in `test_chat_introduction_routing.py` and `test_role_request_intent.py` | Same fixtures cover Claude Code, OpenCode and Grok Build. Live conversations remain unverified. |
| Agent role changes | `test_child_role_session.py` covers joined IDs, fixed roles and parent task changes. | The shared adapter also checks Claude Code across two tasks in one run. OpenCode and Grok Build agent changes were not tested. |
| Resume native collaboration | `test_codex_collaboration_resume.py` covers follow-ups, wrong parents and ended sessions. | The controls use Codex event names. Other hosts retain their own delegation rules. |
| Short approvals | [Approval guide](codex-approvals.md) and `test_codex_approval_choices.py`. An async picker cannot authenticate a decision. | Other hosts keep their existing approval interfaces. No new short-answer protocol is assumed. |

### Earlier host checks

| Feature or fix | Claude Code 2.1.358 | Codex 0.180.0 | OpenCode 1.19.6 | Grok Build 1.0.122 |
| --- | --- | --- | --- | --- |
| Sessions admitted, briefed and recorded without manual commands | Works · `test_claude_hook_cli.py` | Works with the [plugin](codex.md). Run · `test_codex_plugin_cli.py` | Works with the [plugin](opencode.md). Run · `test_opencode_plugin_cli.py` | Works with the plugin. The role's rules arrive with the first tool result, because Grok Build drops text that a hook adds to a message. An answer without a tool call does not have them. Run · `test_grok_plugin_cli.py` |
| Edits checked against the role before they happen | Works · a reviewer's edits left the files unchanged | Works with the [plugin](codex.md). Run · `test_codex_plugin_cli.py`. Codex runs the call if the hook times out or can't start | Works with the [plugin](opencode.md). Run · `test_opencode_plugin_cli.py`. A failing check stops the call | Works. A failing check stops the call. Run · `test_grok_plugin_cli.py` |
| Forbidden edits reported afterwards | Works · Run | Works · the Git check failed the session, and `apply_patch` counts as an edit | Works · the Git check failed the session, and `edit` and `write` count as edits | Not tested · No separate Grok case recorded |
| Shell use noted in the record | Works · Run | Works · `exec_command` is recognized | Works · `bash` is recognized | Not tested · No separate Grok case recorded |
| A role chosen from the first message ([#161](https://github.com/Reality-Rode/core/issues/161)) | Works with pull request 167. Run | Works with pull request 167. Run · "Rename the total function" started as the implementer | Works with the plugin. Run | Works · Run |
| A later message keeps the role | Works · Run | Works with the plugin. Run | Works with the plugin. Run | Works · Run |
| Each role available as its own agent | Works · `test_claude_plugin_cli.py` | Works after its [optional setup](codex.md#role-agents). Run · `test_codex_plugin_cli.py` | Works with the [plugin](opencode.md), without files. Run · `test_opencode_plugin_cli.py` | Works. The plugin adds `realityrode:rr-<role>` with the role's model and effort, and without edit tools. Run · `test_grok_plugin_cli.py` |
| Token use for each session | Works after its optional setup. Run | Works inside the RealityRode folder. Run · the tokens and role appeared in the usage report. For a project elsewhere they show as unavailable. See [reasons](#gaps-that-stay-for-now) | Works with the [plugin](opencode.md), without extra setup. Run · `test_opencode_plugin_cli.py` | Works for each finished reply, for the session and each agent. Grok Build counts an agent in its session's reply too, and RealityRode takes it out there. Run · `test_grok_plugin_cli.py` |
| Token use for each agent | Works after its optional setup. Run | Works with the plugin, inside the RealityRode folder. Run · an agent's turn is linked to its own record | Works with the plugin. Run | Works for each finished reply, for the session and each agent. Grok Build counts an agent in its session's reply too, and RealityRode takes it out there. Run · `test_grok_plugin_cli.py` |
| Large-session warning during the work | Works after its optional setup. Run | Works with the [plugin](codex.md), without extra setup. Run · `test_codex_plugin_cli.py` | Works with the plugin. Run · one warning at 105,000 tokens | Works · Run |
| Warning only when history was really inherited ([#147](https://github.com/Reality-Rode/core/issues/147)) | Works for a forked chat and a `fork` agent, because Claude Code names both. Run · `test_claude_hook_cli.py` | Works with [pull request 163](https://github.com/Reality-Rode/core/pull/163), which reports its own runs. Not repeated here | Works for a forked chat, which OpenCode marks only in its title. A fork that got another title first is missed. Agents never inherit history. Run · `test_opencode_plugin_cli.py` | Works for a forked chat. Run · `test_grok_plugin_cli.py` |
| Chat names and waiting chats on the Projects page | Works · `claude_code/test_chat_signals_cli.py` | Works with the plugin, except for titles. Codex does not say who wrote one. Run · `codex_cli/test_codex_chat_signals_cli.py` | Works with the plugin, except for titles. OpenCode writes them from the first message. Run · `opencode_cli/test_opencode_chat_signals_cli.py` | Works. Only a title that you gave the chat is used. Run · `grok_cli/test_grok_chat_signals_cli.py` |
| Install, health check, update and removal in one guide | Works · `test_claude_plugin_cli.py` | Works · the [guide](codex.md)'s commands, on Linux and Windows | Works · the [guide](opencode.md)'s commands | Works · Read the [guide](grok-build.md) and its check command |
| Project instructions and the workflow skill found | Works · Run | Works · `AGENTS.md` and the skill reached the model | Works · `AGENTS.md` and the skill reached the model | Not tested · No separate Grok case recorded |
| Model suggestions that say when a provider has none | Works · `anthropic` has suggestions | Works · `openai` has suggestions | Works · `xai` has suggestions. `google`, `openrouter` and `opencode` report `none` | Works · Read the shared `xai` model suggestions |
| Long handoffs keep the required rules | Works · Run | Works · with a 20,000-character handoff the rules arrived. Codex cut the middle of the handoff and said so | Works · the whole handoff arrived | Not tested · No separate Grok case recorded |
| Assigned folders without a final slash ([#142](https://github.com/Reality-Rode/core/issues/142)) | Works · Run | Works · the shared Git check accepted `src` and reported a file outside it | Works · Read the same shared check | Not tested · No separate Grok case recorded |
| Knowledge proposals labelled with the application | Works · Read the plugin passes `--host claude-code` | Works. Run with the README setup. Without `--host` the label is `unknown` | Works · labelled `opencode` without `--host` | Not tested · No separate Grok case recorded |
| Proof that a delegated agent ran | Missing · Run · `native_handoff` asks for a Codex turn. See [reasons](#gaps-that-stay-for-now) | Not tested in this check | Missing · Read · same refusal. See [reasons](#gaps-that-stay-for-now) | Missing · Read the Codex-only `native_handoff` check. See [reasons](#gaps-that-stay-for-now) |
| Managed workflow steps | Works · `test_managed_claude_cli.py` | Not tested in this check. It needs an account | Missing. Run · `--provider opencode` is refused. See [reasons](#gaps-that-stay-for-now) | Not tested · No managed Grok run in this audit |

For Grok Build, the earlier run also verified that an agent gets its own role and record and that the knowledge server works. These two results used the same 1.0.122 fixture.

### Changes shared by the adapters

The links identify the change being checked. The host versions are the suite baselines above. A shared source check does not establish how an individual client displays a result.

| Feature or fix | Claude Code 2.1.358 | Codex 0.180.0 | OpenCode 1.19.6 | Grok Build 1.0.122 |
| --- | --- | --- | --- | --- |
| A request for a specialist starts with its role ([#170](https://github.com/Reality-Rode/core/pull/170), [#207](https://github.com/Reality-Rode/core/pull/207), [#216](https://github.com/Reality-Rode/core/pull/216)) | Works. Run with the security reviewer | Works. Run with the security reviewer | Works. Run with the security reviewer | Works. Run with the security reviewer |
| Forbidden edits are recorded before a role change ([#218](https://github.com/Reality-Rode/core/pull/218)) | Works · Run | Works · Run | Works · Run | Works · Run |
| A session whose folder was deleted is recorded ([#219](https://github.com/Reality-Rode/core/pull/219)) | Works · Run | Works · Run | Works · Run | Works · Run |
| Files that an organization lists as written by its tools do not fail a session ([#229](https://github.com/Reality-Rode/core/pull/229)) | Works · Run | Works · Run | Works · Run | Works · Run |
| Changes that other sessions recorded are not blamed on this one ([#179](https://github.com/Reality-Rode/core/pull/179)) | Works · Read the same Git check | Works · Read the same Git check | Works · Read the same Git check | Works · Read the same Git check |
| A better role outside the selected workflow is named ([#173](https://github.com/Reality-Rode/core/pull/173)) | Works · Read the same start text | Works · Read the same start text | Works · Read the same start text | Works · Read the same start text |
| Studio sessions in their own Git worktree ([#198](https://github.com/Reality-Rode/core/pull/198)) | Works · Read Studio prepares the folder, whatever application runs in it | Works · Read Studio prepares the folder, whatever application runs in it | Works · Read Studio prepares the folder, whatever application runs in it | Works · Read Studio prepares the folder, whatever application runs in it |

### Later changes at `06235f5`

This table identifies tests for changes made after the historical comparison. The named cases passed in the offline Windows run of 496 provider tests and 405 related cases. These results apply to the adapters at this revision. Shared cases exercise routing logic below the client, so client-specific messaging needs a separate check.

| Change and test evidence | Claude Code adapter | Codex adapter | OpenCode adapter | Grok Build adapter |
| --- | --- | --- | --- | --- |
| Starting a busy project ([#256](https://github.com/Reality-Rode/core/pull/256)) | Not tested · no timing run | Not tested · no timing run | Not tested · no timing run | Not tested · no timing run |
| Choose an editing role for a fix but honor read-only requests ([#260](https://github.com/Reality-Rode/core/pull/260)) | Works · Run shared `test_edit_requests.py` | Works · Run shared `test_edit_requests.py` | Works · Run shared `test_edit_requests.py` | Works · Run shared `test_edit_requests.py` |
| Assignment limits for helpers ([#261](https://github.com/Reality-Rode/core/pull/261), [#263](https://github.com/Reality-Rode/core/pull/263)) | Works · Run `test_an_agent_has_the_limits_of_its_own_role` for agent role limits | Works · Run `test_codex_agents_need_both_roles_to_allow_edits` | Not tested · no helper assignment probe | Not tested · no helper assignment probe |
| Report changes in a sibling worktree ([#267](https://github.com/Reality-Rode/core/pull/267)) | Works · Run `test_complete_reports_other_worktree_edits` | Not tested · no client report probe | Not tested · no client report probe | Not tested · no client report probe |
| Delegate a follow-up to the assigned worker ([#272](https://github.com/Reality-Rode/core/pull/272)) | Works · Run `test_delegated_feature_and_followup_stay_with_the_worker` | Not tested · no fresh-worker probe | Not tested · no fresh-worker probe | Not tested · no fresh-worker probe |
| Reuse equivalent approvals ([#277](https://github.com/Reality-Rode/core/pull/277)) | Works · Run `test_needless_codes.py` | Works · Run `test_needless_codes.py` | Not tested · absent from fixture | Not tested · absent from fixture |

## Studio drafting

These connection checks are separate from chat hooks. Studio used Codex 0.179.0. Gemini was exercised with a replacement network call. OpenCode and xAI connection requests are tracked in [#101](https://github.com/Reality-Rode/core/issues/101) and [#100](https://github.com/Reality-Rode/core/issues/100).

| Check | Claude Code 2.1.358 | Codex 0.179.0 | Gemini API fixture (no CLI) |
| --- | --- | --- | --- |
| A file named with `@` is not read | Works · `test_studio_drafting_cli.py` | Works. Run with Studio's thread settings. Only the name was sent | Works. Run with the network call replaced. Only the name was sent |
| Other sessions cannot add text to a draft | Works · `test_studio_drafting_cli.py` | Works · `codex queue` could not reach Studio's temporary thread, but did reach an ordinary one | Not possible. Read · a direct request has no session to write to |
| Personal instructions, skills and tools stay out | Works · Run | Works · planted instructions and a skill stayed out, and no tools were offered | Not possible. Read · a direct request loads none |
| Invalid frontmatter is reported as an invalid response | Works · Read the same shared check | Works. Run with a stand-in connection | Works · `test_studio_connections.py` |

Managed Gemini steps are missing. The synthetic provider check rejected `--provider gemini`. Live drafts for every connection belong to [#97](https://github.com/Reality-Rode/core/issues/97).

## Gaps that stay for now

- Codex reads only the first line of logs outside the project to keep other work private. Broader token reporting needs the owner's decision.
- Delegated agent proof currently requires a Codex turn. Claude Code has the CC-12 check in the [compatibility plan](plans/claude-code-compatibility.md). OpenCode and Grok need equivalent trustworthy evidence before a successful delegation can be asserted.
- Managed workflow steps for OpenCode and Gemini need isolation studies like those for [Codex](plans/codex-isolation.md) and [Claude Code](plans/claude-isolation.md).
- Grok Build drops text attached to a prompt. A chat with no tool result can miss its brief. OpenCode identifies a fork by its title, so renaming it early can hide that signal. These are limits of the available host events.
- A missing manual title is safer than labeling an automatically generated title as the user's choice. The Codex and OpenCode integrations cannot reliably prove who supplied a title.
- The separate issues [#281](https://github.com/Reality-Rode/core/issues/281) and [#282](https://github.com/Reality-Rode/core/issues/282) track the Studio planner and the Codex approval experience. Their candidate interfaces were not exercised by the switch check.

## Keep this page current

Follow the [contributor rule](issue-ownership.md#check-the-other-providers). For each changed behavior, record the host version, the observed result and its evidence. Link an issue for a gap or explain why it remains. Use “Not tested” for missing evidence.
