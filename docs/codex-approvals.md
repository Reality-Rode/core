# Codex approvals

When a role has limits, RealityRode blocks calls that require approval and shows the command and working folder, the requested role or folder change, or the tool and inputs. Review those details before replying.

Send the exact phrase shown in the chat within 15 minutes. For example, send `Approve run pytest request 3` to allow the displayed command or `Decline run pytest request 3` to keep it blocked. A reply applies to one pending request in the same chat. Once approved, that exact call can be retried by the requesting chat or agent until its task or role changes. A call to the same server tool with different inputs needs its own approval.

The desktop app can add one line ending (LF or CRLF) to a standalone reply. RealityRode accepts that ending. Extra lines, quoted messages, and replies embedded in tool output cannot grant approval.

For routine backlog checks, use plain commands such as `git worktree list --porcelain`, `Get-Command python -All`, `gh issue list --repo owner/repo --state open`, `gh issue view 97 --comments`, or `gh pr checks 123`. The Codex hook also recognizes specific GitHub connector reads such as issue and pull request searches. Each part of a pipeline or command sequence must pass the checks. A read does not grant permission to edit an issue, merge a pull request, redirect output to a file, or run an arbitrary `gh api` request.

Pending codes and broad tool grants from earlier RealityRode versions require a fresh request. The Codex host can also require its own permission for the same call.

## Hosts with synchronous questions

Use the typed reply in a normal Codex chat. The asynchronous chooser response does not carry approval through the hook. The synchronous `message_user.request_user_input` tool requires a host that explicitly enables it for the current mode and can show the complete question.

For a supported host, present a single question using the following fields.

| Field | Value |
| --- | --- |
| ID | `realityrode-approval-<request number>` |
| Header | `RealityRode approval` |
| Question | Copy everything after the initial `RealityRode: ` prefix through `Approval covers this exact call until the task or role changes.` including the line breaks. |
| First option | Label `Approve` and description `Allow this exact call.` |
| Second option | Label `Decline` and description `Keep this call blocked.` |

RealityRode verifies the full question before opening the chooser. It checks the corresponding host response for a single explicit selection on the same request, tool call, chat and turn. If your host cannot present the question, send the exact chat reply.

The hook behavior was checked with Codex CLI 0.179.0 and 0.180.0 in disposable local app-server sessions. The synchronous chooser required an enabled host feature in these checks.
