# Claude Code isolation for managed workflows

Can Claude Code run managed workflow steps with the guarantees that [Codex gives today](codex-isolation.md)? This study tested the installed program, the Claude Agent SDK and a container with Claude Code 2.1.358. It changes no product code.

**Decision:** the owner chose option A on 30 December 2026.

## Recommendation

**Choose option A: the installed `claude` program with strict flags, a fixed environment and a check before any text is sent.** Accept one exact version, keep it off by default and let each person use their own sign-in.

It keeps out everything the tests planted, needs no new dependency and works with a Claude subscription. It is weaker than Codex in these ways, which the owner should accept first:

1. **No operating system sandbox.** Every tool is off, but nothing confines the program itself. Codex also runs its turn in a read-only sandbox without network access.
2. **The check uses an undocumented request.** `get_settings` shows company policy before text is sent, but the public documentation does not describe it.
3. **Updates will interrupt work.** Claude Code [updates itself](https://code.claude.com/docs/en/setup). With an exact version, managed steps stop until RealityRode has tested the new one. A separate pinned copy avoids this.
4. **Many company computers will be refused.** Any company policy fails the check, even a harmless one.
5. **Some details about the computer are sent.** Claude Code adds the working folder, system version, shell and date. A temporary folder path often contains the person's user name.
6. **The sign-in is a file on Windows and Linux,** [stored in the user's profile](https://code.claude.com/docs/en/authentication) and not in the operating system keyring.

## Options for the owner

| Option | Good for | Cost |
| --- | --- | --- |
| **A. Installed program with a subscription (recommended)** | People who already use Claude Code | The six points above |
| **B. Installed program in bare mode** | Slightly stricter work on the same computer. It adds no computer details and cannot receive messages from other sessions. | An API key billed per request, and points 1 to 4 |
| **C. Container** | Untrusted input, or work that needs a real boundary around the program | Docker, a Linux build of Claude Code, a separate sign-in or API key, and a gateway to limit the network |
| **D. Do not proceed** | Keeping one managed provider | None. Claude stays available for Studio drafts, copied prompts and guided work. |

A and B differ by one flag, so CC-14 could support both. The Claude Agent SDK is not an option here. It starts the same program, so it adds no isolation, and it needs a new dependency.

[CC-14](claude-code-compatibility.md) builds the chosen option.

## Guarantees

**Proven** means a repeatable offline test shows it. **Partly** means a named gap remains. **No** means it is not available. "Studio" means the test covers Studio's existing Claude Code connection, which CC-14 can reuse.

| Codex guarantee | A and B. Installed program | C. Container |
| --- | --- | --- |
| No personal or project instructions | Proven | Proven, host files are absent unless shared |
| Nothing else added to the prompt | Partly. Both add one identity line, and A adds computer details. | Partly, same |
| No skills, agents, plugins or MCP servers | Proven | Partly, the check is clean but nothing was planted |
| Empty tool catalog. A tool call does nothing and is visible. | Proven | Partly, not tested inside |
| Files named in the text are not read | Proven. A needs a switch. | Proven, unless the file is shared |
| No text from other sessions | Proven for A with a setting. B opens no inbox, by its documentation. | Partly, not tested |
| No inherited environment | Partly. One variable can change a request, so the launcher must list each one. Studio does. | Proven, only listed variables enter |
| Company hooks refused before text is sent | Partly, through `get_settings`. Tested on Linux only. | Partly, through `get_settings` |
| Clean state confirmed before text is sent | Partly, through `get_settings`. The check itself sends nothing. | Partly, same |
| Exact reviewed version | Proven, any other version fails the check | Proven |
| Read-only, no network for tools | Partly, there are no tools but nothing confines the program | Partly. Read-only is proven. Limiting the network was not tested. |
| Fresh session, prompt not saved | Proven for the prompt. Other small files can remain. | Partly, the container is removed but that was not checked |
| Fixed destination for requests | Partly. Studio checks it, but only after the text is sent. | Partly, not tested |
| Synthetic check passed first, tied to the account | Partly. Studio has a check for each model and account. | Partly, not built |
| Same account throughout | Partly. Studio checks before and after, not during. | Partly, not tested |
| Requested model only | Proven in Studio | Partly, not tested |
| Input limits of 32,000 and 640,000 bytes | Proven. Studio uses the same limits and the largest task arrives whole. | Partly, not tested |
| Strict protocol: frame limit, no duplicate keys, no unexpected requests | Partly. Studio limits the total size only. | Partly, same |
| Result only after completion and validation | Proven in Studio | Partly, the format is tested |
| Cancel ends the work and nothing is sent again | Proven, including child processes in Studio | Partly, not tested |
| Sign-in held by the operating system keyring | **No** on Windows and Linux. macOS uses its Keychain. | **No** |

The SDK matched the installed program for planted files, plugins, file names and tools when given the same strict options. It passes the caller's whole environment on, and its Python version offers no request for company policy.

The response format is a command argument, so other programs on the computer can see it in the process list. On Windows it must fit in the 32,767 character limit. Codex sends it inside the connection.

## What the tests found

- **Without strict flags, everything loads.** Personal and project instructions, rules, skills, agents, hooks, a plugin and an MCP server all loaded or ran, in a folder nobody had trusted.
- **Turning tools off does not stop file reading.** In safe mode, `@path` in the text is still replaced with that file. `CLAUDE_CODE_DISABLE_ATTACHMENTS=1` stops it.
- **Another session on the computer can write into a strict one.** Its message started a turn before any task was sent. `"crossSessionInbound": "refuse"` stops it.
- **The default context check sends the role instructions** to Anthropic to count their tokens. Asking for `"detail": "summary"` sends nothing.
- **Text that starts with `/` is treated as a command** and never reaches the model. Managed input is JSON, which cannot start with a slash.
- **Company hooks still run in safe mode** and can add text to the prompt. The output shows them only with `--include-hook-events`, and by then the text has been submitted.

## Sign-in and usage rules

Checked on 30 December 2026 in [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) and the [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview). This is a reading of public pages, not legal advice.

- **Subscription:** a person may sign in to the unmodified program with their own subscription. The same page says developers building products should use API keys and may not route requests through subscriptions on behalf of users. Subscription limits assume ordinary, individual use, which long unattended workflows may not fit.
- **Products that run Claude Code** must accept the Commercial Terms, leave every built-in sign-in method available and not pay for or resell usage.
- **Agent SDK:** products may not offer claude.ai sign-in without approval.
- **Container:** each person can use their own API key or sign in inside the container. RealityRode must never copy or store a Claude sign-in.

Option A fits the owner's own use of their own subscription. **Ask Anthropic before offering it to customers.**

## If option A or B is chosen

CC-14 should:

1. Keep one session open per step, with the flags in [`isolation_kit.py`](../../packages/pipeline/tests/claude_code/isolation/isolation_kit.py), an empty folder and a listed environment. Studio's connection sends one request and exits, so this part is new.
2. Run the check in the same file before sending text. Also compare the account and refuse the step on any difference.
3. Send the task as JSON, then refuse the reply on any hook event, unexpected tool call, different model or changed account.
4. Use a working folder whose path has no user name, if possible.
5. Reuse Studio's process handling, so ending a step ends everything it started.
6. Require the synthetic check on each computer before managed work, as Codex does.
7. Decide whether to read company policies and allow harmless ones, and test the check on Windows with a real policy.

## Run the tests

The tests are in [`tests/claude_code/isolation`](../../packages/pipeline/tests/claude_code/isolation). They use scripted replies on this computer, planted files and a dummy key. Follow the [setup steps](../../packages/pipeline/tests/claude_code/README.md), then run:

```bash
python -B -m pytest -q tests/claude_code/isolation
```

| Tests | Also needs |
| --- | --- |
| `test_print_mode.py` | Nothing. GitHub runs these on Windows and Linux. |
| `test_agent_sdk.py` | `claude-agent-sdk`, tested with 0.2.205. Install it outside this project. |
| `test_container.py` | Docker Desktop and `RR_ISOLATION_LINUX_CLI`, the path to the Linux build. |

GitHub skips the last two. Run them by hand before accepting a new version, because only the container tests cover company policy.

The tests cannot show how a real model behaves, and they did not use a real account. Studio's connection has completed small live drafts with a subscription.
