## Summary

Refs #292 and #162. A request to plan a fix, explain it or delegate it should select the role responsible for that action.

## Changes

- [`packages/pipeline/src/pipeline/role_intent.py:L1-L75`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/packages/pipeline/src/pipeline/role_intent.py#L1-L75) identifies a clear request near the start of the message and checks for competing instructions.
- [`packages/pipeline/src/pipeline/session_hook.py:L2055-L2069`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/packages/pipeline/src/pipeline/session_hook.py#L2055-L2069) prioritizes eligible read-only roles while preserving explicit assignments and security reviews.
- [`packages/pipeline/tests/test_role_request_intent.py:L1-L133`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/packages/pipeline/tests/test_role_request_intent.py#L1-L133) checks suggestions, admission and edit permissions on synthetic requests.
- [`docs/roadmap.md:L14`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/docs/roadmap.md#L14) and [`docs/roadmap.md:L68`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/docs/roadmap.md#L68) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

A reference to implementation could outweigh the action a person actually requested. Asking how to fix a bug could therefore give the chat permission to edit files.

## Subsystem Impact

Shared role suggestions and automatic admission. Direct requests to make changes still use the existing editing rules. Ambiguous requests can still use the existing scoring system. Reconcile roadmap and changelist edits with #289 before release.

## Verification

45 tests passed on the implementation branch and again during independent verification. The cases include provider settings for OpenAI, Anthropic and xAI. No live model calls were made.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_role_request_intent.py
```
