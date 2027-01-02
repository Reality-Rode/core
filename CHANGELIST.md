## Summary

Refs #289 and #162. When someone sets up a chat for future work, defer the role choice until they give the team an assignment.

## Changes

- [`packages/pipeline/src/pipeline/claude_hook.py:L339-L396`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/packages/pipeline/src/pipeline/claude_hook.py#L339-L396) routes a direct coordination handoff through the existing checks for a provisional role.
- [`packages/pipeline/src/pipeline/claude_hook.py:L805-L814`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/packages/pipeline/src/pipeline/claude_hook.py#L805-L814) applies the same handoff checks when the assignment is the first message.
- [`packages/pipeline/src/pipeline/claude_hook.py:L1813-L1968`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/packages/pipeline/src/pipeline/claude_hook.py#L1813-L1968) distinguishes chat setup language from a concrete task and recognizes a bounded handoff introduction.
- [`packages/pipeline/tests/test_chat_introduction_routing.py:L1-L279`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/packages/pipeline/tests/test_chat_introduction_routing.py#L1-L279) checks the saved role and edit limits across Claude Code, Codex, Grok and OpenCode fixtures.
- [`docs/roadmap.md:L14`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/docs/roadmap.md#L14) and [`docs/roadmap.md:L68`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/docs/roadmap.md#L68) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/289-chat-introduction-routing/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

The word “create” in a description of a future chat could select Implementer immediately. The later team assignment would then arrive after the automatic role choice was locked.

## Subsystem Impact

Shared provider chat intake. The change leaves already assigned roles in place. It does not grant permissions to workers or change approval requirements. Combine the provisional guidance condition from #297 with the introduction check here. Reconcile the shared roadmap and changelist before release. The separate #257 merge has three existing assertion conflicts with #260.

## Verification

The full test file passed 485 cases in the combined checkout at 866dadb. An independent run on this branch also passed all 200 selected metadata and handoff cases, with 285 deselected. Live host checks are still outstanding.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_chat_introduction_routing.py
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_chat_introduction_routing.py -k "describe_the_project_or_work or metadata or example_project_and_url"
```
