# Claude Code compatibility roadmap

Status: in progress, 30 December 2026. Each package below records its own status once work starts.
Reviewed against `main` at `85324c5` and Claude Code CLI 2.1.358.
Intended home in the repository: `docs/plans/claude-code-compatibility.md`. This is a separate plan. It does not change `docs/roadmap.md` or any other roadmap.

## 1. Where things stand

RealityRode's core is mostly host neutral. Role selection, context packs, session records and the knowledge server all run when called from Claude Code. The connection around that core was built for Codex and OpenCode, so a Claude Code session today works only if the model remembers to run the harness commands by hand.

| Area | Works with Claude Code today? | Short reason |
| --- | --- | --- |
| Admission, role packs, records (manual commands) | Yes | The commands are plain CLI calls. |
| Knowledge server (MCP) | Yes | Connects and answers. New proposals are mislabelled as OpenCode. |
| Studio "Draft with AI" using Claude | By copy and paste only | The `claude-code` provider never starts Claude Code. |
| Automatic admission and recording | No | No adapter exists. Hooking up `admit` directly fails silently. |
| Role limits enforced before an edit | No | Violations are found afterwards, when recording. |
| Model choice per role | No | Roles list xAI and OpenAI models only. |
| Token use, cost and the watchdog's token limits | No | Usage is read from Codex logs only. |
| Native delegation to child agents | No | Requires an active Codex turn. |
| Managed workflows | No | Accepts `mock` or `codex-local` only. |

### Is "Draft with AI" broken?

Partly. With Claude selected, Studio builds a prompt, you paste it into a Claude chat, and you paste the reply back for checking. That path is intentional and its tests pass. It is not automated and has nothing to do with Claude Code despite the provider's name. Automatic drafting exists for Codex and Gemini. Neither was tried with a live account in this review.

## 2. Evidence

**Confirmed** means it was run, or the refusing code was read directly. **Inferred** means it follows from the code or docs but was not observed. Tests ran on Linux with synthetic data. A local stand-in for the model API drove the real Claude Code CLI, so no real Claude model answered. Nothing was run on the owner's Windows PC.

| ID | Finding | Status |
| --- | --- | --- |
| F1 | `admit --provider` with `anthropic`, `claude` or `claude-code` succeeds and returns an xAI model hint without warning. The three names are treated as different providers. `injector.py` (`normalize_provider`, `resolve_model_hint`) | Confirmed, run |
| F2 | Using raw `admit` as a `UserPromptSubmit` hook saves a session record, but the role pack never reaches Claude. The output lacks the `hookSpecificOutput` wrapper. Nothing reports an error. | Confirmed, run |
| F3 | Wrapping the same pack in `hookSpecificOutput.additionalContext` does deliver it. A `SubagentStart` hook delivers context to that subagent only. | Confirmed, run |
| F4 | A `PreToolUse` hook can block a write by one subagent while the main agent's write succeeds. | Confirmed, run |
| F5 | Admitting an existing session again with a new prompt can change its role. "Implement login" followed by "Review the diff" moved the session from implementer to reviewer. | Confirmed, run |
| F6 | `NotebookEdit` and `MultiEdit` by a reviewer are recorded as passing when the git check is off. A shell command that writes a file also passes, with a note that shell commands are not classified. The git check is the existing backstop. `session_hook.py` `EDIT_TOOLS` | Confirmed, run |
| F7 | A record made without an outcome is `unknown`, yet reports `passed: true` when compliant. Each `record` call appends another run. | Confirmed, run |
| F8 | A successful completion can start a workflow completion hook, including one that opens or updates a pull request. `session_hook.py` `_execute_completion_hook`, `pr_changelist_hook.py` | Confirmed, read |
| F9 | Claude Code does not find `.agents/skills/realityrode-workflow`. The same folder under `.claude/skills` is found. | Confirmed, run |
| F10 | Claude Code reads `AGENTS.md` if there is no `CLAUDE.md`. A `CLAUDE.md` hides it unless it contains `@AGENTS.md`. Project setup writes its instructions to `AGENTS.md` only, so projects with a `CLAUDE.md` miss them. `project_onboarding.py` | Loading run; effect on projects inferred |
| F11 | The local workspace `AGENTS.md` is written for Codex. It fixes the provider to `openai` and names Codex models and thread options, so Claude sessions started there get wrong instructions. | Text read; effect inferred |
| F12 | Usage binding reads Codex logs only. Claude sessions get `unavailable`, unless token figures are passed by hand. `usage.py` | Confirmed, run |
| F13 | Native handoff stops with "An active metered originating Codex turn is required". `native_handoff.py` | Confirmed, run |
| F14 | Managed workflows refuse a Claude provider in the CLI, the controller and the engine. Packs are built with `provider="openai"`. `session_hook.py`, `workflow_controller.py`, `workflow_engine.py`, `guided_setup.py` | Confirmed, CLI and controller run; engine read |
| F15 | The knowledge server's `propose` tool writes OpenCode as the owner, tag and source. `mcp_server.py` | Confirmed, read |
| F16 | Built-in role packs were 2,600 to 5,300 characters, under Claude Code's 10,000-character hook limit. Handoffs are not capped: a 20,000-character handoff made a 25,361-character pack. | Confirmed, run |
| F17 | In an untrusted folder, CLI 2.1.358 ignored project hooks and did not start `.mcp.json` servers in `-p` mode. The documentation describes this differently. Passing the same settings with `--settings` and `--mcp-config` worked. | Confirmed, run |
| F18 | Subagents share the parent's `session_id`. `agent_id` tells them apart. | Confirmed, run |

**Existing tests.** The knowledge, runtime, harness, metrics and closed-loop suites passed. The pipeline suite had 2,062 passes, 7 skips and 1 failure, `test_mcp_returns_the_still_only_for_the_current_assignment`. That test passed when run alone. The cause was not investigated. The Studio provider tests and the Claude copy and paste browser-code tests passed. The rest of the dashboard suite was not run.

## 3. Claude Code facts to build on

Claude Code changes quickly. Recheck these against the [hooks](https://code.claude.com/docs/en/hooks), [subagents](https://code.claude.com/docs/en/sub-agents), [skills](https://code.claude.com/docs/en/skills), [headless](https://code.claude.com/docs/en/headless), [memory](https://code.claude.com/docs/en/memory), [monitoring](https://code.claude.com/docs/en/monitoring-usage) and [legal](https://code.claude.com/docs/en/legal-and-compliance) pages before starting a package.

- Hooks receive JSON on stdin. `SessionStart`, `UserPromptSubmit` and `SubagentStart` can add context. `PreToolUse` can deny a call. `SessionStart` and `SubagentStart` cannot block.
- Each injected string is limited to 10,000 characters. Longer text becomes a file plus a 2,000-character preview, and Claude may never open the file.
- `UserPromptSubmit` hooks have 30 seconds. `SessionEnd` hooks share 1.5 seconds, too short for recording and export.
- Exit code 2 blocks. Exit code 1 does not. From 2.1.295, `onFailure: "block"` makes a crashed or timed-out policy hook block the call.
- Use the `command` plus `args` form on Windows to avoid shell quoting differences.
- `SessionStart` also fires after `/clear`, resume and compaction, when the role pack may need to be added again.
- `Stop` fires at the end of every reply, not once per task.
- Session transcript files are internal and can change in any release. Use the `-p` JSON result or OpenTelemetry for usage.
- `claude -p` supports JSON output with a schema. `--bare` does not use a subscription sign-in, so avoid it when the user relies on theirs.
- A product may not collect Claude sign-in tokens or route requests through users' plan credentials. Studio should start the user's own unmodified `claude` program and never touch its credentials. A hosted version needs API keys and commercial terms.

## 4. Design rules for every package

1. **One provider name.** Store `anthropic`. Accept `claude` and `claude-code` as aliases. Keep the host (`claude-code`) in a separate field. The existing Studio ID `claude-code` stays valid so saved choices keep working.
2. **The adapter translates; the harness decides.** Put Claude-specific input and output in new modules. Do not copy admission, policy or record rules into hooks.
3. **Never fail silently.** If admission or injection fails, the session must show it. A successful hook exit is not proof that Claude saw the pack.
4. **Role limits fail closed.** If a policy hook cannot decide, a protected edit is refused.
5. **A finished reply is not a success.** Hooks record `unknown`. Only real evidence or an explicit completion records `passed`. This also prevents F8 from publishing a pull request by accident.
6. **Unknown stays unknown.** Never estimate tokens or cost to fill a gap.
7. **Codex and OpenCode keep working.** Existing tests must pass unchanged unless the package says otherwise.
8. **No private data in logs or fixtures.** Do not store prompts, file contents or credentials. Use synthetic data only.

## 5. Order of work

| ID | Package | Priority | Starts after | Size |
| --- | --- | --- | --- | --- |
| CC-01 | Provider identity and Claude model hints | P0 | Nothing | S |
| CC-02 | Offline Claude Code test rig | P0 | Nothing | M |
| CC-03 | Instructions Claude can find | P0 | Nothing | S |
| CC-04 | Hook adapter: admit, inject, record | P0 | CC-01, CC-02 | L |
| CC-05 | Enforce role limits before edits | P0 | CC-04 | M |
| CC-06 | Installable plugin and health check | P1 | CC-04, CC-05 | M |
| CC-07 | Role subagents | P1 | CC-01, CC-05, CC-06 | M |
| CC-08 | Knowledge server labels and output | P1 | Nothing | S |
| CC-09 | Claude token use, cost and watchdog | P1 | CC-04 | L |
| CC-10 | Studio drafting through Claude Code: backend | P1 | CC-01, CC-02 | L |
| CC-11 | Studio drafting through Claude Code: interface | P1 | CC-10 | M |
| CC-12 | Delegation receipts for Claude subagents | P2 | CC-07, CC-09 | L |
| CC-13 | Managed workflow isolation study | P2 | CC-02 | M |
| CC-14 | Managed workflow provider | P2 | CC-09, CC-13 approved | L |
| CC-15 | Windows pilot, guide and benchmark | P1 | CC-03, CC-06, CC-07, CC-08, CC-09 | M |

Sizes are relative, not time estimates. **Start CC-01, CC-02, CC-03 and CC-08 together**; their files do not overlap. CC-10 can run beside CC-04.

Milestones:

- **A. Usable:** CC-01 to CC-06. A Claude Code session is admitted, receives its role, is stopped from forbidden edits and is recorded, with no manual commands.
- **B. Complete daily use:** CC-07 to CC-11 and CC-15. Subagents, usage and automatic Studio drafting work on Windows.
- **C. Managed work:** CC-12 to CC-14. Claude can take delegated and managed workflow steps.

Shared files need one owner at a time:

| File | Order |
| --- | --- |
| `packages/pipeline/src/pipeline/session_hook.py` | CC-04, CC-05, CC-09, CC-12, CC-14 |
| `packages/pipeline/src/pipeline/claude_hook.py` (new) | CC-04, CC-05, CC-07, CC-09, CC-12 |
| `packages/pipeline/src/pipeline/usage.py` | CC-09, CC-12 |
| `packages/pipeline/src/pipeline/watchdog.py` | CC-05, CC-09 |
| `integrations/claude-code/` (new) | CC-06, CC-07 |
| `.github/workflows/ci.yml` | CC-02, CC-06 |
| `CHANGELIST.md` | Each package, combined at merge |

## 6. Work packages

Paths below are relative to the repository root. `P/` means `packages/pipeline/src/pipeline/` and `T/` means `packages/pipeline/tests/`.

### CC-01. Provider identity and Claude model hints

**Status.** Merged. `admit` lists the fields it returns, so reporting `none` also needed a small addition to `P/session_hook.py`. The D1 models carry no effort level because D1 does not set one.

**Problem.** A Claude session is told to use an xAI model, with no warning (F1).

**Files.** `P/injector.py`, `T/test_injector.py`, `knowledge/roles/*.md`, and the role templates that contain `model_hint` or `model_hints`. Read the local policy and template publication guidance before changing roles or templates.

**Steps**
1. Map `claude` and `claude-code` to `anthropic` in `normalize_provider`.
2. Return where the hint came from: `exact`, `fallback` or `none`. When a provider was requested and has no hint, do not present another provider's model as the recommendation. Say that none is configured.
3. Check every caller of `resolve_model_hint` before changing its return shape. Prefer an added field so existing records still load.
4. Add `anthropic` hints for the eight built-in roles and the shipped templates, using decision D1.
5. Add a test that every shipped role has a hint for each supported provider.

**Done when**
- All three names give the same `anthropic` hint for each built-in role.
- A role without a Claude hint reports `none`, never `xai/...`.
- OpenAI and xAI results are unchanged.

**Leave out.** Switching the session's model. A hint is advice until CC-07.

### CC-02. Offline Claude Code test rig

**Problem.** No test runs Claude Code, so an upgrade could break the integration without notice. F2 looked successful until the model request was inspected.

**Files.** New `T/claude_code/` folder, a new CI job in `.github/workflows/ci.yml`.

**Steps**
1. Build a small local server that imitates the Messages API, returns scripted tool calls and captures requests. Use a dummy key, set `ANTHROPIC_BASE_URL` to localhost, and give each test a temporary home folder.
2. Drive the real CLI with `claude -p --output-format stream-json --verbose`.
3. Add reusable checks: "this text reached the model", "this hook fired", "this file was not written".
4. Save sanitized examples of each hook's input for fast unit tests that do not need the CLI.
5. Run against a pinned version in CI on Linux and Windows. Add a separate, non-blocking job for the latest version.
6. Reproduce F2, F3 and F4 as the first tests. F2 documents the raw command's behavior.

**Done when**
- Tests pass on Linux and Windows without an account or any call to Anthropic.
- Removing the `hookSpecificOutput` wrapper makes the injection test fail.
- The pinned CLI version is recorded in one place.

**Leave out.** Judging answer quality. Scripted replies cannot show that.

### CC-03. Instructions Claude can find

**Problem.** The RealityRode skill is invisible to Claude Code, and generated project instructions are missed when a project has a `CLAUDE.md` (F9, F10, F11).

**Files.** `P/project_onboarding.py`, `T/test_project_onboarding.py`, `.agents/skills/realityrode-workflow/`, new `.claude/skills/realityrode-workflow/`, the related Studio text for Project instructions.

**Steps**
1. Make the skill available under `.claude/skills`. Keep one source text and add a test that both copies match. Do not use symlinks, which are unreliable on Windows.
2. When a target project has a `CLAUDE.md` that does not import `AGENTS.md`, show that in the Project instructions preview. Offer to add a small managed block containing `@AGENTS.md`. Reuse the existing preview, version check and removal behavior.
3. If there is no `CLAUDE.md`, do not create one.
4. Replace `<provider>` in the generated text with a short list that maps each host to its provider name.
5. Draft a host-neutral version of the local workspace `AGENTS.md`, with separate Codex and Claude sections. Give the draft to the owner. That file is outside the repository and other Codex work depends on it.

**Done when**
- A CC-02 style run lists the skill and shows the managed instructions reaching the model, both with and without a `CLAUDE.md`.
- Adding then removing the block restores the original file byte for byte.
- An edited managed block is refused, as it is for `AGENTS.md` now.

**Leave out.** Automatic admission. That is CC-04.

### CC-04. Hook adapter: admit, inject, record

**Status.** Merged. It also handles `SessionEnd`, so a finished session is recorded at the next start. Without that event, a draft waits 24 hours. A child's role is chosen from its agent type, or is its parent's role when the type suggests none, because `SubagentStart` carries no prompt. Prompts are not saved, so a first task is recorded as "Claude Code session". Nothing is registered for users until CC-06.

**Problem.** Admission and recording depend on the model remembering to run commands, and the obvious hook setup fails silently (F2).

**Files.** New `P/claude_hook.py`, new `T/test_claude_hook.py`, small additions to `P/session_hook.py` if a public function is missing.

**Interface.** `python -I -B -m pipeline.claude_hook <event>` reads one JSON object on stdin and writes one valid hook reply. Use the project's configured interpreter.

| Event | Behavior |
| --- | --- |
| `SessionStart` | Add the current role pack again after resume or compaction, if the session is already admitted. |
| `UserPromptSubmit` | Admit on the first prompt. Inject the pack through `additionalContext`. |
| `PostToolUse`, `PostToolUseFailure` | Append tool name, path and tool call ID to a local buffer. Do not save content. |
| `SubagentStart`, `SubagentStop` | Admit and record the child under its own session. |
| `Stop` | Save progress for this turn without claiming success. |

**Steps**
1. Use the Claude `session_id` for the main session. For a child, derive a stable ID from `session_id` and `agent_id`, and use the parent `session_id` as `--workflow-run-id` (F18).
2. Admit once. Later prompts must not call `admit` again, because that can silently change the role (F5). Provide explicit role-change and new-task commands instead.
3. Keep the injected text under 9,000 characters. The role, forbidden actions and required policies must always be inline. If they do not fit, report an error. Move only optional notes or a long handoff to a local file and tell Claude its exact path (F16).
4. Send actions as objects with `tool` and `path`, so edits are classified (F6).
5. Update one draft per task on `Stop`. Finalize it on an explicit completion, a new task or the next session start. Appending a run on every reply would inflate the metrics (F7). Handle abandoned drafts as `unknown`.
6. Never record `passed` from `Stop`. Add a test proving that no completion hook runs (F8).
7. Make repeated events harmless by keying on tool call ID. Use the existing locks for parallel events.
8. On failure, inject a short visible notice that RealityRode is not active, and give the health check command.
9. Send only a short task summary to the record. Follow the harness's current rules for private text.

**Done when**
- Through CC-02, a session with no manual commands is admitted, the captured model request contains the role pack, and one task yields one record.
- Two follow-up prompts keep the same role.
- Two parallel subagents get separate records under one parent.
- A 20,000-character handoff still delivers every required policy inline.
- A forced admission failure is visible to the user and the model.
- Compaction followed by a new prompt still has the role in context.

**Leave out.** Blocking tools (CC-05) and token use (CC-09).

### CC-05. Enforce role limits before edits

**Status.** Merged. CC-06 registers the hook with `POLICY_MATCHER` and `POLICY_ON_FAILURE` from `P/claude_hook.py`. On Windows, 95% of checks finished within 300 ms, including about 70 ms to start Python, so the current design stays. A role without edit rights cannot write any file, including Claude Code's own plan file. Changing the role or task from a limited session asks the user first. A subagent works inside its parent's assigned paths, but has its own role. A reviewer can therefore start an implementer that may edit, as a coordinator does. CC-07 can narrow this.

**Problem.** A reviewer's edit is discovered only when the session is recorded, and some edit tools are missed (F6).

**Files.** `P/claude_hook.py`, `P/session_hook.py` (tool mapping), `P/watchdog.py` (edit tool list), related tests. Reuse `P/edit_scope.py`.

**Steps**
1. Use one shared edit tool list in `session_hook.py` and `watchdog.py`. Include `NotebookEdit` and the older `MultiEdit`.
2. Add `PreToolUse`. Deny file edits when the role forbids `edit-code` or the path is outside the assigned paths. Give Claude a one-sentence reason and what to do instead.
3. Normalize Windows and POSIX paths, `..`, links and letter case before checking.
4. For roles that may not edit, allow a small set of read-only shell commands and ask about the rest. Do not try to prove that arbitrary shell text is safe. Git evidence stays the final check.
5. Decide MCP tools by an explicit list. Ask by default for unknown tools that may write.
6. Set `onFailure: "block"` for policy hooks and require Claude Code 2.1.295 or later.
7. Measure hook time on Windows, since each call starts Python. If the added delay exceeds 500 ms at the 95th percentile, propose a faster local design before release.

**Done when**
- A reviewer's `Edit`, `Write` and `NotebookEdit` are blocked and the files are unchanged.
- An implementer can edit an assigned path but not another one.
- A crashed or timed-out hook blocks the edit.
- A shell write that gets through is still reported by the git check.

**Limit to document.** Hooks guide a cooperative agent. They are not a security sandbox. CC-13 covers stronger isolation.

### CC-06. Installable plugin and health check

**Status.** Merged. The plugin runs from the RealityRode checkout, so updating the checkout updates the plugin. Installing is a printed set of commands that the user runs for one project. Claude Code stores the plugin's settings once per user, so every project shares one interpreter, checkout and organization. It does not pass default setting values to hooks, so all three must be entered. With `-p`, Claude Code 2.1.358 runs plugin hooks in an untrusted folder. The health check therefore treats a hook that really ran as stronger evidence than the saved trust setting.

**Problem.** Copying hook settings by hand is error prone, and hooks can be ignored without an obvious failure (F17).

**Files.** New `integrations/claude-code/` with `.claude-plugin/plugin.json`, `hooks/hooks.json`, `.mcp.json`, `skills/`; new `P/claude_doctor.py`; tests; a validation step in CI.

**Steps**
1. Package the CC-04 and CC-05 hooks, the RealityRode skill and the knowledge server as a plugin named `realityrode`.
2. Ask for the interpreter path, harness checkout and organization through plugin settings. Do not write personal paths into the repository.
3. Use `command` plus `args` so paths with spaces work.
4. Add skills for starting, handing off, completing and checking a session. Completion must ask for an outcome and its evidence.
5. Add a health check that reports Claude Code version, plugin state, folder trust, interpreter, harness revision, organization, knowledge server and **the last hook that actually ran**. A valid settings file alone is not a pass.
6. Never install into the user's global settings without a preview and consent. Provide a clean uninstall that keeps session records.

**Done when**
- `claude plugin validate --strict` passes in CI.
- Install, use, upgrade and uninstall work from a path with spaces on Windows and Linux.
- In an untrusted folder the health check says hooks are inactive and explains the fix.
- Existing user hooks and MCP servers are unchanged.

**Leave out.** Publishing to a public marketplace.

### CC-07. Role subagents

**Status.** Merged. The files hold no role instructions, because `SubagentStart` sends the current ones. An agent whose role can't be assigned may not edit. An implementer agent that a read-only role starts can still edit inside the parent's assigned paths, because a coordinator needs that.

**Problem.** Claude Code can run separate agents with their own model and tools, but RealityRode roles are not available as agents.

**Files.** New `P/claude_agents.py` and tests; generated `integrations/claude-code/agents/*.md`; the child handling in `P/claude_hook.py`.

**Steps**
1. Generate one agent file per role, named `rr-<role>`, from the role definition. Mark it as generated and include a source checksum.
2. Convert the CC-01 hint to Claude's `model` and `effort` fields. Omit a field when there is no Claude hint.
3. Remove editing tools from read-only roles. This backs up CC-05.
4. Keep the agent file short. `SubagentStart` supplies the current pack, so policy updates do not need new files.
5. Pass handoffs through the existing handoff command. Children start with a fresh context.
6. Plugin agents ignore their own `hooks`, `mcpServers` and `permissionMode` fields. Do not rely on those fields for enforcement.
7. For organization roles, generate into the project after a preview, not into the shared plugin.

**Done when**
- A reviewer agent runs on its configured model, receives only the reviewer pack and cannot edit.
- Changing a role without regenerating its agent fails a test.
- An implementer and reviewer appear as separate linked records.

### CC-08. Knowledge server labels and output

**Problem.** Proposals made from Claude are filed as OpenCode work (F15).

**Files.** `packages/knowledge/src/knowledge/mcp_server.py` and its tests, `README.md` section on Claude Code.

**Steps**
1. Accept the host and provider at startup, for example `--host claude-code`. Use them for proposal owner, tag and source. Use `unknown` if not supplied, except that the existing OpenCode setup must keep its label.
2. Return valid JSON text instead of Python dictionary text. First check whether OpenCode reads the current form, and keep it compatible if so.
3. Mark read-only tools as read-only and mark `propose` and `refresh` as changing data.
4. Add short server instructions that say when to search and when to propose.
5. Do not rewrite existing proposals.

**Done when**
- A proposal from Claude names `claude-code` and one from OpenCode is unchanged.
- Every tool result parses as JSON.
- The README setup works on Windows and Linux.

### CC-09. Claude token use, cost and watchdog

**Status.** Merged. Telemetry carries each request's agent ID, which matches the hook's, so subagents are exact. Claude Code sends that ID from version 2.1.310. In-process teammates have none and count toward the main session. With a 1-second export interval, a warning reached Claude during an offline task. The receiver is a program that the user starts, and no trial with daily sessions has been done. Claude Code does not report reasoning tokens for each request.

**Problem.** Claude sessions have no usage, so the dashboard shows no cost and the watchdog cannot warn about context size (F12).

**Files.** New `P/claude_usage.py` and tests; `P/usage.py`, `P/economics.py`, `P/pricing.py`, `P/watchdog.py`; binding code in `P/session_hook.py` and `P/claude_hook.py`; dashboard types if a field is added.

**Steps**
1. Add a `claude-code` meter source. Refuse unknown sources as now.
2. For `claude -p` runs, read `usage`, `modelUsage` and `total_cost_usd` from the JSON result.
3. For interactive sessions, accept Claude Code's OpenTelemetry data on a receiver bound to `127.0.0.1`. Keep token counts, model, session ID, agent ID and time. Do not enable prompt or tool content logging. Make this optional and start with a short trial, because event delay and Windows setup are untested.
4. Convert counts correctly. The harness treats cached tokens as part of input, while Claude reports cache reads and cache writes separately. Harness input is therefore input plus cache reads plus cache writes.
5. Add cache-write tokens and prices, including separate 5-minute and 1-hour rates. Until those prices exist, leave cost unknown when cache writes are present.
6. Label cost as an API-price estimate. A subscription user does not pay that amount per session.
7. Count each request once. Attribute child use to the child and include it once in the parent's total.
8. Give the watchdog the latest request's context size, not the session's running total.

**Done when**
- Fixtures with cached input, cache writes, two models and a subagent match hand-worked totals.
- Missing telemetry shows `unavailable`, never zero.
- Codex records produce the same totals as before.
- A synthetic session that crosses a watchdog limit receives the warning through a hook.

**Leave out.** Parsing Claude's transcript files.

### CC-10. Studio drafting through Claude Code: backend

**Status.** Merged. Small real drafts with a subscription account work. One failed with a message about the connection, most likely because of invalid frontmatter in the reply. Studio now reports that as an invalid response. The response format is a command argument because the CLI accepts it no other way, so a workflow draft shows the organization's role and policy IDs in the local process list. Prompts and account details never appear there.

**Problem.** Claude is the only managed Studio provider without automatic drafting.

**Files.** New `P/studio_providers/claude_cli.py` and tests; `P/studio_connections.py`, `P/studio_preferences.py`, `P/drafter.py`, `P/shadow_interview.py`, `dashboard/server/authoringPlugin.ts` if the request type changes. Leave `P/studio_providers/claude_code.py`, the paste path, intact.

**Steps**
1. Add a provider ID, `claude-local`. Keep `claude-code` for the paste path so saved preferences still load.
2. Find the user's installed `claude`. Check its version and read `claude auth status`. Never read, store or pass on a token. Direct the user to sign in with Claude Code itself.
3. Run one request at a time as a child process, with the prompt on stdin and never on the command line. Use:

   ```text
   claude -p --output-format json --json-schema <schema> --model <model>
     --tools "" --strict-mcp-config --safe-mode
     --no-session-persistence --max-turns <n> --system-prompt-file <file>
   ```

   This combination started and sent a request offline with tools off. A complete drafted answer has not been tested. Confirm the flags on the pinned version. Do not use `--bare`.
4. Run in an empty temporary folder so project instructions and files do not enter the draft.
5. Before the connection is marked ready, run a synthetic check with `--output-format stream-json --verbose` and read its start-up event. Refuse the connection if it shows project tools, MCP servers or plugins. Use a planted hook in the tests to prove hooks are off. Company-managed settings may still apply, so report that case clearly.
6. Clear inherited `ANTHROPIC_API_KEY` for a subscription connection, or show plainly that an API key will be billed. Never switch billing without telling the user.
7. Validate `structured_output` with the same checks as Codex and Gemini. Treat `is_error`, missing output, timeout and cancellation as failures. End the whole process tree on cancel, including on Windows.
8. Offer model aliases and exact IDs that pass a small synthetic check. Mark others as unverified.

**Done when**
- Offline tests cover a valid draft, invalid JSON, sign-in required, usage limit, timeout, cancel, unsupported version and missing CLI.
- Plan, draft, refine and Shadowing all use the connection.
- A planted `CLAUDE.md`, hook and MCP server have no effect on the draft.
- Prompts and account details do not appear in process arguments or logs.
- With the owner's go-ahead, one synthetic draft completes on their Windows PC.

### CC-11. Studio drafting through Claude Code: interface

**Status.** Merged. Every state was checked with synthetic replies, because a live draft still waits for D3. The browser check is `dashboard/scripts/claude-connection-smoke.mjs`. It needs a local Chromium browser and does not run in CI.

**Problem.** The paste path is easily mistaken for a Claude Code connection.

**Files.** `dashboard/src/components/ClaudeHandoff.tsx`, the Studio model picker and connection components, `dashboard/src/lib/{claudeHandoff,modelSelection,studioCatalog}.ts`, dashboard tests, `docs/studio-connections.md`.

**Steps**
1. Show two clear choices: **Claude Code (automatic)** and **Claude chat (copy and paste)**.
2. Show whether Claude Code is missing, too old, signed out, ready or failing, with one next action.
3. Before the first run, say what will be sent and which account type will be used.
4. If an automatic draft fails, keep the user's text and offer copy and paste. Do not switch by itself.
5. Reuse existing job progress, cancel and retry behavior.

**Done when**
- Each connection state has a browser test, in light and dark themes and by keyboard.
- Saved `claude-code` choices open the paste path.
- The guide describes both paths accurately.

### CC-12. Delegation receipts for Claude subagents

**Problem.** The harness cannot confirm that a Claude child agent ran, which model it used or what it cost (F13).

**Files.** New `P/claude_handoff.py` and tests; `P/usage.py`, `P/claude_hook.py`; links from `P/session_hook.py`. Leave `P/native_handoff.py` for Codex unless a small shared interface is agreed first.

**Steps**
1. Write down which guarantees the Codex receipt gives today, then mark which ones Claude can match.
2. Build a receipt from the parent session, `agent_id`, agent type, pack checksum, start and stop times, observed model and CC-09 usage.
3. Bind each start to one approved handoff. Refuse reuse, a wrong role, a wrong pack and a missing stop.
4. Record the observed model separately from the requested model.
5. Treat the child's final message as its claim, not as verification.

**Done when**
- Tests cover parallel children, a nested child, resume, interruption, replay and a model mismatch.
- Missing usage leaves the receipt incomplete.
- Existing Codex handoff tests pass unchanged.

### CC-13. Managed workflow isolation study

**Status.** [The study](claude-isolation.md) is written. The owner chose option A on 30 December 2026: the installed program with strict flags and a check before any text is sent. The study names six weaknesses that come with it.

**Problem.** Managed work requires a fresh thread, denied tools and a verified structured result. It is not yet known how well Claude Code can prove these (F14).

**Files.** New `docs/plans/claude-isolation.md` and offline experiments under `T/claude_code/isolation/`. No production code.

**Steps**
1. List every guarantee in `docs/plans/codex-isolation.md` and `P/codex_provider.py`.
2. Compare three options: `claude -p` with restricted flags, the Claude Agent SDK, and `claude -p` in a container.
3. Test planted instructions, skills, hooks, MCP servers, plugins and inherited environment variables. Test extra tool calls, oversized input, cancellation and a changed CLI version.
4. Check the current sign-in and usage rules for each option. An Agent SDK product should use an API key.
5. Recommend one option, or recommend not proceeding, and list the guarantees that cannot be met.

**Done when**
- Every guarantee is marked proven, partly proven or not available, with a repeatable test.
- The owner has chosen an option. CC-14 does not start before that.

### CC-14. Managed workflow provider

**Status.** Merged and off by default. See [the guide](../managed-claude.md). A whole workflow passes offline with the real program and a stand-in for the model service. With the owner's approval, one small synthetic workflow also completed on Windows with a real subscription and the smallest model on 30 December 2026. It included a rejection by the reviewer. An earlier try stopped safely when Claude reused an artifact ID, because the made-up role text did not ask for a new one.

**Problem.** Managed workflows accept Codex or the mock provider only (F14).

**Files.** New `P/claude_provider.py` and tests; `P/workflow_controller.py`, `P/workflow_engine.py`, `P/guided_setup.py`, `P/policy_injection.py`, the workflow parser in `P/session_hook.py`, related dashboard run controls.

**Steps**
1. Replace the Codex-only checks with a small provider interface. Move Codex behind it first, with no behavior change, as a separate pull request.
2. Add the Claude provider using the option approved in CC-13. Keep an exact list of allowed programs, arguments, versions and transports.
3. Replace fixed `provider="openai"` values with the run's provider.
4. Keep the engine in charge of applying patches. Claude returns a result or patch and receives no direct write access.
5. Keep independent checks independent. Claude's own report never satisfies a required test, review or security check.
6. Keep one provider for each dispatched step. A retry must not switch provider without a new decision.

**Done when**
- A mocked workflow passes every stage, including rejection, retry, restart and cancellation, using the Claude provider.
- Unapproved arguments, versions and tool calls are refused before work is accepted.
- Stored Codex runs still open and resume.
- With approval, one small synthetic workflow completes on Windows.

### CC-15. Windows pilot, guide and benchmark

**Problem.** Offline Linux tests do not prove that this works for daily Windows use, or that role packs help Claude.

**Files.** New `docs/claude-code.md`; additions to `P/startup_benchmark.py` and its tests for a provider option; README link.

**Steps**
1. Write a setup guide covering install, health check, first session, subagents, usage, upgrade and removal.
2. Run the plugin on the owner's Windows PC with a disposable project. Cover PowerShell, Git Bash, paths with spaces, resume, compaction and two parallel agents.
3. Add `anthropic` to the startup benchmark and keep results separate by provider.
4. With an agreed spending limit, compare the same synthetic tasks with and without role packs. Report task results, forbidden edits, tokens and delay. Include failures.
5. Run ten ordinary tasks before calling the integration ready.

**Done when**
- A new user completes setup from the guide alone.
- Ten of ten sessions are admitted and recorded once, with no manual harness commands.
- Any forbidden edit is either blocked or reported.
- The published result states the sample size and Claude Code version.

**Status.** [The setup guide](../claude-code.md) is written. Its commands worked on Windows from a fresh copy, with a separate Claude Code settings folder.

The trial on 30 December 2026 used Claude Code 2.1.358 on Windows, Claude Haiku 5.5 and Claude Sonnet 5.6, and a made-up project in a folder with a space in its name.

- Ten of ten tasks were admitted and recorded once, with no manual harness commands. No read-only role changed a file.
- Eight of ten did what was asked. "Review the code and fix any bug" and "Run the tests" stopped where RealityRode asks the user first, because the trial had nobody to answer.
- The first round showed that requests such as "Rename this function" started with a read-only role. A clear request for a change now starts as the implementer. The ten tasks above ran with the first version of that change. The final version is stricter and was tested offline only. With it, "Write tests, but don't change the source" also asks the user first.
- Resume, compaction and parallel agents were tested offline only, with a stand-in for the model service.

Not done: steps 3 and 4, and any test on a Mac. One round of ten tasks is too small to measure quality.

## 7. Decisions for the owner

Work can start on the recommended defaults. D3 and D4 need an answer only when their package is reached.

| ID | Decision | Recommended default | Needed by |
| --- | --- | --- | --- |
| D1 | Which Claude models should roles suggest? | Opus 5.6 for planning, coordination and both review roles. Sonnet 5.6 for implementation, testing and research. Haiku 5.5 for monitoring. This is a starting point, not a measured result. | CC-01 merge |
| D2 | Should Studio keep copy and paste after automatic drafting works? | Yes, as a fallback for people without Claude Code. | CC-11 |
| D3 | How much may live tests spend? | No live calls until a limit is set. Offline tests need no account. | CC-10 live check, CC-15 |
| D4 | Should Claude run managed workflows? | **Yes, option A of the [isolation study](claude-isolation.md)**, chosen on 30 December 2026. | CC-14 |

## 8. Main risks

| Risk | Response |
| --- | --- |
| Claude Code changes hook behavior | Pin a tested version, test the latest separately, and show the version in the health check. |
| Hooks look installed but do not run | Report the last real hook event and test what reached the model. |
| Python start-up slows every tool call | Measure on Windows in CC-05 before release. |
| Automatic recording triggers publication | `Stop` never records success. Test this explicitly. |
| Codex users regress | Keep Claude code in new modules and run existing tests with each package. |
| Subscription and API billing are confused | Show the active account type and never switch it silently. |

## 9. Brief for each worker

1. Read this document's sections 2 to 4 and your package. You do not need the original review.
2. Follow `docs/issue-ownership.md`. Claim one package, use a fresh branch and worktree from the latest `origin/main`, and edit only its files.
3. Recheck the findings your package cites. The code or Claude Code may have changed since `85324c5` and 2.1.358.
4. Write the failing test first where the package fixes a finding.
5. Use synthetic data. Do not use a live account, change global Claude settings or touch the live dashboard checkout without the owner's approval.
6. Run the package tests and the existing pipeline tests. Report commands, results, what was not tested and any limit found.
7. If the design needs to change, stop and raise it before widening the scope.
8. Update this document's status in the delivery pull request. Leave the other roadmaps to their owners unless asked.
