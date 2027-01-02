## Summary

Refs #291 and #162. Let an active Codex coordinator start and contact native agents without requiring a new approval for each encrypted message.

## Changes

- [`packages/pipeline/src/pipeline/codex_hook.py:L58-L66`](https://github.com/Reality-Rode/core/blob/fix/291-codex-native-delegation/packages/pipeline/src/pipeline/codex_hook.py#L58-L66) identifies the six current controls and their legacy counterparts by exact host tool name.
- [`packages/pipeline/src/pipeline/codex_hook.py:L425-L548`](https://github.com/Reality-Rode/core/blob/fix/291-codex-native-delegation/packages/pipeline/src/pipeline/codex_hook.py#L425-L548) checks session state, binds workers to the parent task and restricts which controls a child may use.
- [`packages/pipeline/tests/test_codex_native_delegation.py:L1-L154`](https://github.com/Reality-Rode/core/blob/fix/291-codex-native-delegation/packages/pipeline/tests/test_codex_native_delegation.py#L1-L154) exercises coordinator retries, interrupted sessions, worker scope, handoffs and lookalike tools.
- [`docs/roadmap.md:L12`](https://github.com/Reality-Rode/core/blob/fix/291-codex-native-delegation/docs/roadmap.md#L12) and [`docs/roadmap.md:L66`](https://github.com/Reality-Rode/core/blob/fix/291-codex-native-delegation/docs/roadmap.md#L66) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/291-codex-native-delegation/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

The previous adapter treated a native launch as an unknown tool. The approval covered only that request, so a retry with a different encrypted payload triggered another prompt.

## Subsystem Impact

Only the Codex adapter handles these spellings. Workers still need their own admission and edit permissions. The existing approval matcher is unchanged. Only the spawn spelling was observed in a live refusal. The other five spellings await host confirmation. Reconcile the branch changelist with the other routing drafts before release.

## Verification

83 tests passed with synthetic hook events. No host installation or live agent credentials were used by these tests.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_codex_native_delegation.py packages/pipeline/tests/test_codex_hook.py
```
