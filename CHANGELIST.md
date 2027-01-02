## Summary

Refs #292 and #162. A request to plan a fix, explain it or delegate it should select the role responsible for that action.

## Changes

- [`packages/pipeline/src/pipeline/claude_hook.py:L317-L390`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/packages/pipeline/src/pipeline/claude_hook.py#L317-L390) keeps advice requests provisional so the next assignment can still choose a role.
- [`packages/pipeline/src/pipeline/role_intent.py:L1-L107`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/packages/pipeline/src/pipeline/role_intent.py#L1-L107) identifies a clear request near the start of the message and checks for competing instructions.
- [`packages/pipeline/src/pipeline/session_hook.py:L2055-L2069`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/packages/pipeline/src/pipeline/session_hook.py#L2055-L2069) prioritizes eligible read-only roles while preserving explicit assignments and security reviews.
- [`packages/pipeline/tests/test_role_request_intent.py:L1-L207`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/packages/pipeline/tests/test_role_request_intent.py#L1-L207) checks suggestions, admission and edit permissions on synthetic requests.
- [`docs/roadmap.md:L14`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/docs/roadmap.md#L14) and [`docs/roadmap.md:L68`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/docs/roadmap.md#L68) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/292-role-request-intent/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

A reference to implementation could outweigh the action a person actually requested. Asking how to fix a bug could therefore give the chat permission to edit files.

## Subsystem Impact

Shared role suggestions and automatic admission. Direct requests to make changes still use the existing editing rules. Ambiguous requests can still use the existing scoring system. The shared chat adapter overlaps #289. Keep its introduction check and this branch’s provisional guidance check when combining the changes. Reconcile the roadmap and changelist before release.

## Verification

141 tests passed for role selection and security routing. Another 56 adapter cases passed, including the three that initially failed when an advice question locked the chat into a role. These checks use synthetic requests.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_role_request_intent.py packages/pipeline/tests/test_security_review_routing.py
```

```powershell
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_claude_hook.py -k 'text_that_the_user_did_not_type or first_message or request_for_a_change'
```
