## Summary

Refs #294 and #282. Codex accepts a single line ending after an exact approval or decline. A restricted chat can also list worktrees and inspect supported backlog items without asking for approval on every read.

## Changes

- [`packages/pipeline/src/pipeline/codex_hook.py:L36-L163`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/packages/pipeline/src/pipeline/codex_hook.py#L36-L163) recognizes a complete standalone response, specific GitHub operations and bounded arguments for read commands.
- [`packages/pipeline/src/pipeline/codex_hook.py:L317-L350`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/packages/pipeline/src/pipeline/codex_hook.py#L317-L350) keeps Codex read permissions separate from the other adapters.
- [`packages/pipeline/src/pipeline/claude_hook.py:L1948-L2141`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/packages/pipeline/src/pipeline/claude_hook.py#L1948-L2141) checks individual pipeline stages with the calling adapter’s read rules and preserves the shared classifier default.
- [`packages/pipeline/tests/test_codex_hook.py:L725-L810`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/packages/pipeline/tests/test_codex_hook.py#L725-L810) exercises approval replies, supported reads, unknown commands, typographic quotes and refusal of remote URL reads and PowerShell command discovery.
- [`packages/pipeline/tests/codex_cli/test_codex_plugin_cli.py:L325-L350`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/packages/pipeline/tests/codex_cli/test_codex_plugin_cli.py#L325-L350) adds a disposable CLI check for a standalone decision.
- [`docs/codex-approvals.md:L7-L12`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/docs/codex-approvals.md#L7-L12) explains where the permissions end.
- [`docs/roadmap.md:L12`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/docs/roadmap.md#L12) and [`docs/roadmap.md:L66`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/docs/roadmap.md#L66) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/294-standalone-codex-approvals/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

A desktop reply can end with a newline even when the person sent only the requested phrase. Requiring another reply or asking permission to list worktrees interrupts routine work.

## Subsystem Impact

The existing exact-call and role limits still apply. A single `Get-Content “my file”` read still works. Other commands using typographic quotes require approval because shells can interpret them differently. PowerShell command discovery can load a module and still needs approval. The GitHub connector names are covered by fixtures. Verify their live spelling separately. Reconcile with #295 and the other adapter drafts before release.

## Verification

All 257 Codex and approval regression tests passed on the final code. The first recheck had 256 passes and one failure because the quoting change blocked a simple PowerShell file read. An intermediate integration run exposed eight failures when the shared test runner lost its default classifier. All eight passed after restoring that default. The installed CLI check is left to CI.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_codex_hook.py packages/pipeline/tests/test_needless_codes.py
```
