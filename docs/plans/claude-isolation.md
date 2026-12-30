# Claude Code isolation for managed workflows

Can Claude Code run managed workflow steps with the guarantees that [Codex gives today](codex-isolation.md)? This study tested three ways to do it with Claude Code 2.1.358. It changes no product code.

## Recommendation

**Use the installed `claude` program in streaming print mode, with strict flags, a fixed environment and a check before any text is sent.** Accept one exact version, keep it off by default and let each person use their own sign-in.

It matches most of the Codex guarantees, needs no new dependency and builds on the connection Studio already uses. Three gaps need the owner's agreement:

1. **The check relies on an undocumented request.** Claude Code answers `get_settings`, which shows company policy, but the public documentation does not describe it. An exact version pin limits the risk. Each new version needs the tests run again.
2. **There is no operating system sandbox.** Every tool is off, but the program itself can still read files and use the network as the signed-in person. Codex also runs its turn with a read-only sandbox.
3. **The sign-in is a file on Windows and Linux.** Claude Code [keeps it in the user's profile](https://code.claude.com/docs/en/authentication), not in the operating system keyring. Only macOS uses its Keychain.

If gap 2 is not acceptable, choose the container. If gap 1 is not acceptable, do not proceed.

## Options for the owner

| Option | Good for | Cost |
| --- | --- | --- |
| **A. Installed program, strict (recommended)** | People who already use Claude Code. Works with a subscription or an API key. | The three gaps above |
| **B. Container** | Untrusted input, or work that needs a real boundary around the program | Docker, an API key billed per request, a Linux build of Claude Code and a gateway that limits the network |
| **C. Do not proceed** | Keeping one managed provider | Claude stays available for Studio drafts, copied prompts and guided work |

The Claude Agent SDK is not offered as an option. It starts the same program, so it adds no isolation. It also passes the whole environment on, adds a dependency and should use an API key.

[CC-14](claude-code-compatibility.md) starts only after the owner picks A or B.

## Guarantees

**Proven** means a repeatable offline test shows it. **Partly** means the test or the design leaves a named gap. **No** means it is not available.

| Codex guarantee | A. Program | SDK | B. Container |
| --- | --- | --- | --- |
| Only the given instructions, no personal or project files | Proven | Proven with strict options | Proven, no host files are mounted |
| No skills, agents, plugins or MCP servers | Proven | Proven with strict options | Proven |
| Empty tool catalog. A tool call does nothing and is visible | Proven | Partly, same program but not tested | Partly, same program but not tested |
| Files named in the text are not read | Proven, needs a switch | Proven, needs a switch | Proven, even without the switch |
| No inherited environment | Proven if the launcher picks each variable | **No**, the SDK passes everything on | Proven, only listed variables enter |
| Hooks refused before text is sent | Partly, needs `get_settings` | **No**, the SDK has no such request | Partly, needs `get_settings` |
| Loaded state confirmed before text is sent | Partly, needs `get_settings` | Partly, instructions and servers only | Partly, needs `get_settings` |
| Exact reviewed version | Proven, the program reports it | Proven, the SDK also bundles one | Proven |
| Read-only, no network for tools | Partly, no tools exist but nothing confines the program | Partly, same | Partly. Read-only is proven. Limiting the network was not tested |
| Fresh session, nothing kept | Partly, the prompt is not saved, other small files can be | Partly, same | Proven, the container is removed |
| Same account before and after | Partly, checked before and after but not during | Partly, same | Not needed, the launcher supplies the key |
| Requested model only | Proven in Studio | Partly, not tested | Partly, not tested |
| Input limits of 32,000 and 640,000 bytes | Proven, the largest task arrives whole | Partly, not tested | Partly, not tested |
| Result only after completion and validation | Proven in Studio | Proven for the format | Proven for the format |
| Cancel ends the work, nothing is sent again | Proven, including child processes in Studio | Partly, not tested | Partly, not tested |
| Sign-in held by the operating system keyring | **No** on Windows and Linux | **No** | **No**, needs an API key |

The response format is a command argument, so other programs on the computer can see it in the process list. On Windows it must fit in the 32,767 character limit. Codex sends it inside the connection.

## What the tests found

- **Plain `claude -p` loads everything.** Personal and project instructions, rules, skills, agents, hooks, a plugin and an MCP server all loaded or ran, in a folder nobody had trusted.
- **Turning tools off does not stop file reading.** In safe mode, `@path` in the text is still replaced with that file. `CLAUDE_CODE_DISABLE_ATTACHMENTS=1` stops it.
- **Text that starts with `/` is treated as a command** and never reaches the model. Managed input is JSON, which cannot start with a slash.
- **Flags do not cover the environment.** One inherited variable changed the request itself.
- **Company hooks still run in safe mode** and can add text to the prompt. The output shows them only with `--include-hook-events`, and by then the text has been submitted. Asking `get_settings` first shows the policy while nothing has been sent.
- **Bare mode is a little stricter.** It ignores `@path` and [opens no inbox](https://code.claude.com/docs/en/cross-session-messaging) for messages from other sessions, but it accepts an API key only. In safe mode, a launcher must also refuse messages from other sessions. That was not tested.

## Sign-in and usage rules

Checked on 30 December 2026 in [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) and the [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview). This is a reading of public pages, not legal advice.

| Option | Sign-in | Rule |
| --- | --- | --- |
| A | The person's own subscription or API key | A person may sign in to the unmodified program with their own subscription. A product that runs Claude Code must accept the Commercial Terms, leave every sign-in method available and not pay for or resell usage. |
| SDK | API key | Products may not offer claude.ai sign-in without approval. |
| B | API key | Copying a subscription sign-in into a container would mean handling Claude credentials, which developers may not do. |

Subscription limits assume ordinary, individual use. Long unattended workflows may not fit that. Ask Anthropic before offering option A to customers.

## If option A is chosen

CC-14 should:

1. Start the program with the flags in [`isolation_kit.py`](../../packages/pipeline/tests/claude_code/isolation/isolation_kit.py), an empty folder and a listed environment that includes the attachment switch.
2. Ask for the version, account, settings, instructions, servers and agents. Refuse the step unless the version matches exactly and every list is empty.
3. Send the task as JSON, then refuse the reply on any hook event, unexpected tool call, different model or changed account.
4. Refuse messages from other sessions and test that.
5. Reuse Studio's process handling, so ending a step ends everything it started.
6. Pass the synthetic check on each computer before managed work is allowed, as Codex does.

## Run the tests

The tests are in [`tests/claude_code/isolation`](../../packages/pipeline/tests/claude_code/isolation). They use scripted replies on this computer, planted files and a dummy key. Follow the [setup steps](../../packages/pipeline/tests/claude_code/README.md), then run:

```bash
python -B -m pytest -q tests/claude_code/isolation
```

| Tests | Also needs |
| --- | --- |
| `test_print_mode.py` | Nothing. GitHub runs these on Windows and Linux. |
| `test_agent_sdk.py` | `claude-agent-sdk`, tested with 0.2.205. Install it outside this project. |
| `test_container.py` | Docker and `RR_ISOLATION_LINUX_CLI`, the path to the Linux build. |

They cannot show how a real model behaves, and they did not use a real account. Studio's connection has completed small live drafts with a subscription.
