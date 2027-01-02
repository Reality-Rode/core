# Codex approvals

When a role has limits, RealityRode blocks calls that require approval and shows the command and working folder, the requested role or folder change, or the tool and inputs. Review those details before replying.

If the chat shows one complete action and asks for a short reply, send **Approve** or **Decline** as your next message within 15 minutes. RealityRode checks that the host reported that exact question at the end of the previous turn and that only one request is pending. A changed question, an intervening message or a host that omits the final answer disables the shortcut.

If several requests are pending or the host cannot verify the question, use the action-specific reply. For example, send `Approve run pytest request 3` or `Decline run pytest request 3`. A reply applies to one pending request in the same chat. Once approved, that exact call can be retried by the requesting chat or agent until its task or role changes. A call to the same server tool with different inputs needs its own approval.

The desktop app can add one line ending (LF or CRLF) to a standalone reply. RealityRode accepts that ending. To grant approval, the reply must come from the user as its own message, without any extra lines or surrounding text.

For routine backlog checks, use plain commands such as `git worktree list --porcelain`, `Get-Date -Format o`, `gh issue list --repo owner/repo --state open`, `gh issue view 97 --comments`, or `gh pr checks 123`. The Codex hook checks each command's options and values. Each stage of a pipeline or command sequence must qualify on its own, including any PowerShell JSON conversion. The hook also recognizes specific GitHub connector reads such as issue and pull request searches.

With a read-only role, actions such as editing an issue, merging a pull request, calling `gh api`, or redirecting output to a file require approval. `Get-Command` also requires approval, including with `-ListImported`, because command discovery can load PowerShell modules. Commands that print configured Git remote URLs, such as `git remote get-url origin` and `git remote -v`, require approval because the URLs can contain credentials.

Pending codes and broad tool grants from earlier RealityRode versions require a fresh request. The Codex host can also require its own permission for the same call.

## Hosts with synchronous questions

Use the typed reply in a normal Codex chat. To offer the short reply, present only the complete action, scope and short question from the refusal, omitting the RealityRode prefix and numbered alternatives. The asynchronous picker acknowledges that a question was sent but does not authenticate the choice. The hook redirects approval options to the chat before showing that picker. Pasted answer data cannot authorize a call.

The synchronous `message_user.request_user_input` tool requires a host that explicitly enables it for the current mode and can show the complete question.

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
