# RealityRode

> **Your agents' road to the reality you choose.**

Production-reality evaluation harness and knowledge stack for agentic AI.

RealityRode helps teams measure and close the gap between agent evaluations and real production behavior. It combines a realistic evaluation harness (fault injection, multi-run consistency, outcome verification against systems of record) with a Git-backed, MCP-served knowledge/context layer so agents have enforceable, versioned context and teams can track whether better context and better evals actually improve production outcomes.

## Why

Most agent pilots fail in production. The usual gaps are:
- Evals that do not reflect real tool behavior, failure modes, or multi-step consistency.
- Missing or unenforceable company knowledge/context.
- No clear signal connecting eval improvements to production success rates, silent failures, or verified task completion.

RealityRode is built to make those gaps measurable and actionable.

## Core pieces

### Evaluation harness
- Realistic tool mocks and fault injection (timeouts, partial failures, schema drift, rate limits, etc.).
- Multi-run consistency scoring (`pass^k`).
- Outcome assertions against systems of record (not just model self-reports).
- Deterministic checks + calibrated LLM judges.
- CI gates that block on regression against production-correlated metrics.

### Knowledge / context stack
- Git-backed structured Markdown with YAML frontmatter (id, type, source, owner, confidence, effective dates, supersedes, tags).
- Served via MCP so agents can retrieve and reason over versioned, attributable knowledge.
- Closed loop: production failures can propose knowledge updates or new eval cases.

### Measurement focus
We prioritize metrics that correlate with production reality:
- Retrospective catch rate (failures caught by the harness before they ship).
- Eval-to-production correlation / replay correlation.
- Knowledge consultation rate.
- Verified task success rate.
- Silent failure rate.
- Judge calibration against human or system-of-record ground truth.

## Status

First slices of runtime, knowledge MCP, eval harness, metrics, closedloop, and pipeline exist under `packages/`. The product UI is `dashboard/` (data from `python -m pipeline.export_ui`). Policy-agent eval cases live in `evals/cases/`. The next-work plan is [docs/product-roadmap.md](docs/product-roadmap.md). The product UI is `dashboard/` only.

## Installing the Harness for Agent Injection

RealityRode is platform-agnostic: any coding agent (**OpenCode**, **Claude Code**, **Codex**, **Cursor**, or a custom CLI/MCP agent) can attach to the harness to receive role/policy injection packs, enforce forbidden actions, and record run telemetry.

### 1. Install the Python packages once

Clone this repo and install the six workspace packages in editable mode into `.venv` so `pipeline.session_hook` and `knowledge.mcp_server` run cleanly from any directory:

**macOS / Linux:**
```bash
git clone https://github.com/Reality-Rode/core.git reality-rode
cd reality-rode
python3 -m venv .venv
.venv/bin/pip install -e packages/knowledge -e packages/runtime -e packages/harness -e packages/metrics -e packages/closedloop -e packages/pipeline
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/Reality-Rode/core.git D:\reality-rode\core
cd D:\reality-rode\core
python -m venv .venv
.venv\Scripts\pip.exe install -e packages/knowledge -e packages/runtime -e packages/harness -e packages/metrics -e packages/closedloop -e packages/pipeline
```

### 2. Core CLI Injection Loop (works on every platform)

Before acting on a task, the agent calls `admit` to get its injected role + policy pack; after finishing, it calls `record` and `export_ui`:

```bash
# 1) Admit a session and emit the injected role + policy pack
/path/to/reality-rode/.venv/bin/python -B -m pipeline.session_hook admit \
  --session <session-id> \
  --task "<user task description>" \
  --auto-role

# Optional: inspect which role fits a task before admitting
/path/to/reality-rode/.venv/bin/python -B -m pipeline.session_hook suggest-role \
  --task "<user task description>"

# 2) After completing work, record the turn and refresh dashboard data
/path/to/reality-rode/.venv/bin/python -B -m pipeline.session_hook record \
  --session <session-id> \
  --actions "read_file,edit_file,run_tests" \
  --shell-ran
/path/to/reality-rode/.venv/bin/python -B -m pipeline.export_ui
```

*(On Windows, replace `/path/to/reality-rode/.venv/bin/python` with `D:\reality-rode\core\.venv\Scripts\python.exe`.)*

#### Using a shared Python environment with a worktree

Editable installs can point to a different checkout than the one you are using.
For example, an older installed `pipeline` may reject `--provider` even when the
current worktree supports it. Set `PYTHONPATH` to the source directories in the
intended worktree before running **each** admission, recording, and export
command. In PowerShell, from any directory:

```powershell
$rrCheckout = 'D:\path\to\your\current-worktree' # replace with your checkout
$rrPython = 'D:\path\to\your\.venv\Scripts\python.exe' # existing environment
$env:PYTHONPATH = (Get-ChildItem (Join-Path $rrCheckout 'packages') -Directory |
    ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'

& $rrPython -B -m pipeline.session_hook admit --session '<session-id>' `
    --task '<task summary>' --auto-role --provider openai
```

Use the same setup and session ID for `record` and `export_ui` in later shell
invocations. The provider flag selects the provider-specific model hint; it does
not install or select a model. Exports default to the selected worktree's
`dashboard/public/data`; pass `--out <existing-dashboard-data-directory>` if
your dashboard keeps its history in a different checkout. Keep runtime session
and dashboard data out of source commits.

### 3. Connect the Knowledge MCP Server by Platform

Replace `/path/to/reality-rode` with your local clone path (and use `.venv/Scripts/python.exe` on Windows).

#### OpenCode (`opencode.json`)
```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "realityrode-knowledge": {
      "type": "local",
      "command": ["/path/to/reality-rode/.venv/bin/python", "-B", "-m", "knowledge.mcp_server"],
      "enabled": true
    }
  }
}
```

#### Claude Code (CLI or `.mcp.json`)
```bash
claude mcp add realityrode-knowledge -- /path/to/reality-rode/.venv/bin/python -B -m knowledge.mcp_server
```
Or in `.mcp.json` at your project root:
```json
{
  "mcpServers": {
    "realityrode-knowledge": {
      "command": "/path/to/reality-rode/.venv/bin/python",
      "args": ["-B", "-m", "knowledge.mcp_server"]
    }
  }
}
```

#### Codex (`~/.codex/config.toml`)
```toml
[mcp_servers.realityrode-knowledge]
command = "/path/to/reality-rode/.venv/bin/python"
args = ["-B", "-m", "knowledge.mcp_server"]
```

#### Cursor (`.cursor/mcp.json`)
```json
{
  "mcpServers": {
    "realityrode-knowledge": {
      "command": "/path/to/reality-rode/.venv/bin/python",
      "args": ["-B", "-m", "knowledge.mcp_server"]
    }
  }
}
```

### 4. Drop-in Agent Instructions (`AGENTS.md` / `CLAUDE.md` / Skill)

Add this snippet to your project's `AGENTS.md` (OpenCode, Codex, Cursor) or `CLAUDE.md` (Claude Code) so the agent automatically pulls its injected pack on every task:

```markdown
## RealityRode Role & Policy Injection
1. At the start of every task, run:
   `python -B -m pipeline.session_hook admit --session <session-id> --task "<task>" --auto-role`
2. Obey the injected role, required policies, and forbidden rules returned by `admit`.
3. Before finishing, log your turn and refresh telemetry:
   `python -B -m pipeline.session_hook record --session <session-id> --actions "<comma-separated-actions>" --shell-ran`
   `python -B -m pipeline.export_ui`
```

## Run Dashboard Locally

From `core` with Node 22 and the venv at `.venv`:

```powershell
# export UI data
$env:PYTHONPATH = "packages/pipeline/src;packages/knowledge/src;packages/harness/src;packages/metrics/src;packages/closedloop/src;packages/runtime/src"
.venv\Scripts\python.exe -B -m pipeline.export_ui

# dashboard (localhost with Authoring Studio enabled)
cd dashboard
npm install
npm run dev
```

Open http://localhost:5173 (or run `npm run dev:lan` for read-only LAN preview on port `5174`). See also [docs/roadmap.md](docs/roadmap.md).

## License

Apache License 2.0. See [LICENSE](LICENSE).
