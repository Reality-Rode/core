# RealityRode

> **Your agents' road to the reality you choose.**

RealityRode organizes agent work around versioned knowledge, roles, policies and workflows. It records what agents do and helps teams check whether the work produced the intended result.

## Start here

- **[Use RealityRode with Claude Code](docs/claude-code.md)** takes you from install to a first session.
- **[Use RealityRode with Codex](docs/codex.md)** does the same for Codex.
- **[Use RealityRode with OpenCode](docs/opencode.md)** does the same for OpenCode.
- **[Use RealityRode with Grok Build](docs/grok-build.md)** does the same for Grok Build.
- **[Provider parity](docs/provider-parity.md)** shows what works in Claude Code, Codex and OpenCode, and what is missing.
- **[Give a job to Grok Bot or another assistant](docs/other-assistants.md)** with a role's instructions, even though it has no plugin.
- **[Current roadmap](docs/roadmap.md)** lists the next assignments and their acceptance checks. [Claim an issue](docs/issue-ownership.md) before starting work in a separate chat.
- **[Organization Manager](docs/organization-manager.md)** is built into Studio for existing and new organizations. Use it to draft a role, policy or workflow for review.
- **[Architecture today](docs/architecture.md)** explains the session hook, knowledge server, evaluation harness and dashboard. The [runtime proposal](docs/plans/organization-runtime.md) describes future authorization and independent verification.
- **[Local folder access](docs/folder-access.md)** explains how engineers ask the user for task-specific access when a folder is blocked. The policy applies to every organization and team.
- **[Organizations](docs/plans/multi-organization-architecture.md)** covers the existing software template, project selection and separate data directories.
- **[Benchmark guide](docs/injection-benchmark.md)** explains the existing checks. Offline [startup checks](docs/plans/startup-benchmark-plan.md) and a [Game Dev Studio pilot](docs/plans/game-dev-studio.md) are available. Real model trials and the [blind comparison](docs/plans/studio-benchmarks.md) remain open.
- **[Review and share policies](docs/policy-review.md)** covers chat suggestions, owner approval, bulk metadata changes and role assignments.

## What you can run today

Admit a task, inspect the injected role and policies, record actions and review the resulting [dashboard](dashboard/README.md). The harness supports fault injection, repeated trials and checks against a supplied system of record. The default judge is a stub. A recorded session pass can include an unknown outcome. See [metric definitions](docs/metrics.md) before interpreting a score.

## Installing the harness

Use Python 3.12 or later. Install the six workspace packages from the same checkout. Use the virtual environment's interpreter for the CLI and MCP server.

The `git checkout` line selects the [latest release](https://github.com/Reality-Rode/core/releases/latest). To work on RealityRode itself, skip it and stay on `main`. See [how to update](docs/claude-code.md#update).

### 1. Install the Python packages once

**macOS / Linux**

```bash
git clone https://github.com/Reality-Rode/core.git reality-rode
cd reality-rode
git checkout --quiet "$(git tag --list 'v*' --sort=-v:refname | grep -v -e - | head -n 1)"
python3 -m venv .venv
.venv/bin/pip install -e packages/knowledge -e packages/runtime -e packages/harness -e packages/metrics -e packages/closedloop -e packages/pipeline
source .venv/bin/activate
```

**Windows (PowerShell)**

```powershell
$rrRoot = Join-Path $HOME 'reality-rode' # or any folder you prefer
git clone https://github.com/Reality-Rode/core.git "$rrRoot\core"
cd "$rrRoot\core"
git checkout --quiet (git tag --list 'v*' --sort=-v:refname | Where-Object { $_ -notmatch '-' } | Select-Object -First 1)
python -m venv .venv
.venv\Scripts\pip.exe install -e packages/knowledge -e packages/runtime -e packages/harness -e packages/metrics -e packages/closedloop -e packages/pipeline
.\.venv\Scripts\Activate.ps1
```

### 2. Admit and record a task

Use a fresh session ID, a short non-sensitive task summary and the same organization throughout. Run these examples from the repository root with the environment activated. Replace the example ID for each new run. The provider selects a model hint.

```sh
python -B -m pipeline.session_hook suggest-role --task "Review the project README" --org default
python -B -m pipeline.session_hook admit --session review-001 --workflow-run-id review-001 --task "Review the project README" --auto-role --provider openai --org default
```

Read the returned role, required policies and forbidden actions before working. After the task, record only the actions taken. Use `--outcome passed` or `--outcome failed` for a known result, otherwise use `unknown`. Add `--shell-ran` when shell commands ran.

```sh
python -B -m pipeline.session_hook record --session review-001 --actions read_file --outcome unknown --org default
python -B -m pipeline.export_ui --org default
```

#### Using a shared Python environment with a worktree

Editable installs can point to a different checkout than the one you are using.
For example, an older installed `pipeline` may reject `--provider` even when the
current worktree supports it. Set `PYTHONPATH` to the source directories in the
intended worktree before running **each** admission, recording, and export
command. In PowerShell, from any directory:

```powershell
$rrCheckout = '<path to your checkout or worktree>'
$rrPython = '<path to your environment>\Scripts\python.exe'
$env:PYTHONPATH = (Get-ChildItem (Join-Path $rrCheckout 'packages') -Directory |
    ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'

& $rrPython -B -m pipeline.session_hook admit --session '<session-id>' `
    --task '<task summary>' --auto-role --provider openai --org default --repo $rrCheckout
```

Repeat the setup in each new shell. Pass the same session ID to `record` and use the same organization and repository for admission, recording and export. Use `--out` only for an intentional export destination. Keep session records and dashboard exports out of source commits.

### 3. Connect the Knowledge MCP Server by Platform

Replace `/path/to/reality-rode` with the RealityRode checkout and use `.venv/Scripts/python.exe` on Windows. Match the organization in the CLI, export and MCP configuration. For a named organization, replace `default` everywhere and restart the MCP server. The server binds once at startup.

`--host` and `--provider` label new proposals with the application and model provider they came from. Without `--host`, the server recognizes OpenCode by its client name and labels any other host `unknown`. Existing proposals keep their labels.

If the interpreter is shared, point its executable at the shared environment, set the host’s `PYTHONPATH` to the same package sources as the CLI, and leave `--repo` pointing at the intended RealityRode checkout. The game project belongs in the organization manifest.

#### OpenCode

Follow the [setup guide](docs/opencode.md). Its plugin adds this server and records sessions.

To connect only the server, use `opencode.json`:
```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "realityrode-knowledge": {
      "type": "local",
      "command": ["/path/to/reality-rode/.venv/bin/python", "-B", "-m", "knowledge.mcp_server", "--org", "default", "--repo", "/path/to/reality-rode"],
      "enabled": true
    }
  }
}
```

#### Claude Code

Follow the [setup guide](docs/claude-code.md). It installs the [RealityRode plugin](integrations/claude-code/README.md). It adds this server, session hooks, role checks before edits, skills and a health check.

To connect only the server, use the CLI or `.mcp.json`:
```bash
claude mcp add realityrode-knowledge -- /path/to/reality-rode/.venv/bin/python -B -m knowledge.mcp_server --org default --repo /path/to/reality-rode --host claude-code --provider anthropic
```
Or in `.mcp.json` at your project root:
```json
{
  "mcpServers": {
    "realityrode-knowledge": {
      "command": "/path/to/reality-rode/.venv/bin/python",
      "args": ["-B", "-m", "knowledge.mcp_server", "--org", "default", "--repo", "/path/to/reality-rode", "--host", "claude-code", "--provider", "anthropic"]
    }
  }
}
```

#### Codex

Follow the [setup guide](docs/codex.md). Its plugin adds this server and session hooks.

To connect only the server, use `~/.codex/config.toml`:
```toml
[mcp_servers.realityrode-knowledge]
command = "/path/to/reality-rode/.venv/bin/python"
args = ["-B", "-m", "knowledge.mcp_server", "--org", "default", "--repo", "/path/to/reality-rode", "--host", "codex", "--provider", "openai"]
```

#### Cursor (`.cursor/mcp.json`)
```json
{
  "mcpServers": {
    "realityrode-knowledge": {
      "command": "/path/to/reality-rode/.venv/bin/python",
      "args": ["-B", "-m", "knowledge.mcp_server", "--org", "default", "--repo", "/path/to/reality-rode", "--host", "cursor"]
    }
  }
}
```

### 4. Instructions for a host agent

Adapt the [CLI sequence](#2-admit-and-record-a-task) in the project’s agent instructions. Give each worker its own session ID and share the parent’s workflow-run ID. Specify the approved checkout, provider and organization. Require the host to read the pack, obey its boundaries, report alignment failures and record the actual outcome. Follow the [experiment contract](docs/experiment-loop.md) when working in an isolated campaign.

## Run the dashboard

See the [dashboard guide](dashboard/README.md) for setup and the [UI reference](docs/ui-spec.md) for routes and data boundaries.

## License

Apache License 2.0. See [LICENSE](LICENSE).
