# Run managed workflow steps with Claude Code

A managed step can run in the Claude Code program installed on your computer, with your own sign-in. This is off until you turn it on. RealityRode never reads, copies or stores the sign-in.

Read the [isolation study](plans/claude-isolation.md) first. It lists the ways this is weaker than Codex, including a sign-in kept in a file on Windows and Linux.

## Turn it on

1. Install Claude Code **2.1.358** and sign in with `claude`. Any other version is refused, because the isolation check relies on reports that another version could change. Claude Code can update itself, and an update stops these steps until RealityRode supports the new version.
2. Add `live_providers` to your organization and repository entry in the private `.reality-rode/workflow-access.json` file in your user profile. Never commit that file.

   ```json
   "live_providers": ["claude-local"]
   ```

3. Dispatch a step with an exact model name. Short names such as `opus` are refused, because they can mean another model later.

   ```sh
   echo '{"expected_version":1}' | python -B -m pipeline.session_hook workflow dispatch --org studio --run review-01 --provider claude-local --model claude-sonnet-5-6 --request-json -
   ```

Remove the entry to turn it off. The file is read again before every delivery.

## What happens in each step

1. A synthetic value makes the whole trip first, on your computer and account. It uses a little of your usage. A step gets no real text unless this passes.
2. A new session opens in an empty folder. Tools, settings files, project instructions, MCP servers, saved transcripts and messages from other sessions are off.
3. The session reports its version, account, instructions, servers and settings. Any difference stops the step **before it gets any text**. Company-managed settings count as a difference.
4. The task is sent. A call to any tool, a hook, another model or a changed account refuses the reply.
5. The controller receives a structured result. Claude cannot write files. The controller applies patches, and your own checks decide whether a step passes.

A step keeps the provider it was assigned, including on a retry. If a delivery fails after the text may have been sent, [decide what happened](plans/workflow-v2.md) before you retry.

| Refusal | What to do |
| --- | --- |
| `REFUSE_ROLLOUT` | Add `claude-local` to `live_providers`. |
| `REFUSE_NOT_INSTALLED`, `REFUSE_CLI_VERSION` | Install Claude Code 2.1.358. |
| `REFUSE_SIGNED_OUT`, `REFUSE_AUTH_EXPIRED` | Run `claude` and sign in. |
| `REFUSE_TIMEOUT` | The computer or the service was too slow. Check what happened before you retry. |
| `REFUSE_ACCOUNT_CHANGED` | The account changed during the step. Dispatch again with the account you want. |
| `REFUSE_MANAGED_SETTINGS` | Your company manages Claude Code on this computer. These steps are not supported there. |
| `REFUSE_TOOL_ISOLATION` | Something extra was loaded or used. Do not retry until you know what. |
| `REFUSE_MODEL` | Use an exact, supported model name. |

## Limits

- Use it for your own work with your own account. Ask Anthropic before offering it to customers.
- The refusals were tested against a local stand-in for the model service. With a real account, one small workflow with made-up text has completed on Windows.
- Detecting company-managed settings was tested on Linux only.
- Other programs on this computer can see the reply format in the list of running processes. It holds no task text.
- The program runs as you. The empty folder and closed tools limit what the model can do, not what the program itself could do.
- On Windows the empty folder is under `ProgramData` when possible, because Claude Code tells the model its folder and your profile path contains your user name.
