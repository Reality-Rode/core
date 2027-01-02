## Summary

Refs #97. Exercise recovery across failed Studio refinements without calling a live provider.

## Changes

- [`packages/pipeline/tests/test_studio_provider_recovery.py:L1-L55`](https://github.com/Reality-Rode/core/blob/feat/studio-provider-recovery-97/packages/pipeline/tests/test_studio_provider_recovery.py#L1-L55) checks canceled sign-in, stale and cross-organization selections, reconnect and malformed refinement recovery.
- [`docs/studio-connections.md:L84-L100`](https://github.com/Reality-Rode/core/blob/feat/studio-provider-recovery-97/docs/studio-connections.md#L84-L100) describes recovery and separates simulated coverage from live verification.
- [`docs/roadmap.md:L15`](https://github.com/Reality-Rode/core/blob/feat/studio-provider-recovery-97/docs/roadmap.md#L15) and [`docs/roadmap.md:L68`](https://github.com/Reality-Rode/core/blob/feat/studio-provider-recovery-97/docs/roadmap.md#L68) track the outstanding live checks.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/feat/studio-provider-recovery-97/CHANGELIST.md#L1-L21) records scope and results.

## Why

A failed refinement should leave the original draft available for an explicit retry.

## Subsystem Impact

Studio tests and documentation only. Live provider qualification requires authorized test connections, approved synthetic prompts and a spending limit. Independent review and security review remain pending.

## Verification

From the checkout root in PowerShell, 122 tests passed. The providers were simulated.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
& 'python' -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_studio_provider_recovery.py packages/pipeline/tests/test_studio_connections.py packages/pipeline/tests/test_studio_provider_gemini.py packages/pipeline/tests/test_studio_claude.py packages/pipeline/tests/test_studio_claude_cli.py packages/pipeline/tests/test_drafter.py
```
