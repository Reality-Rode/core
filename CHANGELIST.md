## Summary

Refs #289 and #162. When someone sets up a chat for future work, defer the role choice until they give the team an assignment.

## Changes

- [`packages/pipeline/src/pipeline/claude_hook.py:L363-L393`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/packages/pipeline/src/pipeline/claude_hook.py#L363-L393) routes a direct coordination handoff through the existing checks for a provisional role.
- [`packages/pipeline/src/pipeline/claude_hook.py:L1811-L1906`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/packages/pipeline/src/pipeline/claude_hook.py#L1811-L1906) distinguishes chat setup language from a concrete task and recognizes a bounded handoff introduction.
- [`packages/pipeline/tests/test_chat_introduction_routing.py:L1-L158`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/packages/pipeline/tests/test_chat_introduction_routing.py#L1-L158) checks the saved role and edit limits across Claude Code, Codex, Grok and OpenCode fixtures.
- [`docs/roadmap.md:L14`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/docs/roadmap.md#L14) and [`docs/roadmap.md:L68`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/docs/roadmap.md#L68) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

The word “create” in a description of a future chat could select Implementer immediately. The later team assignment would then arrive after the automatic role choice was locked.

## Subsystem Impact

Shared provider chat intake. The change leaves already assigned roles in place. It does not grant permissions to workers or change approval requirements. Coordinate the roadmap with #292 and the existing adapter drafts before release.

## Verification

133 tests passed with synthetic conversations. Live host checks are still outstanding.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_chat_introduction_routing.py
```
