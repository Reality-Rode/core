## Summary

Refs #290 and #97. Studio can preview a recovered policy draft whose header is a JSON object or YAML flow mapping.

## Changes

- [`packages/pipeline/src/pipeline/authoring.py:L545-L557`](https://github.com/Reality-Rode/core/blob/fix/290-studio-policy-preview/packages/pipeline/src/pipeline/authoring.py#L545-L557) inserts missing injection tags before the closing brace of a flow mapping and keeps block headers in block form.
- [`packages/pipeline/tests/test_policy_preview_frontmatter.py:L1-L88`](https://github.com/Reality-Rode/core/blob/fix/290-studio-policy-preview/packages/pipeline/tests/test_policy_preview_frontmatter.py#L1-L88) checks the preview diff, metadata, Markdown body and absence of writes.
- [`docs/roadmap.md:L15`](https://github.com/Reality-Rode/core/blob/fix/290-studio-policy-preview/docs/roadmap.md#L15) and [`docs/roadmap.md:L68`](https://github.com/Reality-Rode/core/blob/fix/290-studio-policy-preview/docs/roadmap.md#L68) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/290-studio-policy-preview/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

The provider accepted a valid document. Appending a second mapping after the header made the next parse fail before the owner could inspect the diff.

## Subsystem Impact

Policy preparation is shared by preview and later authoring operations. The change preserves the existing rules for explicit and inherited tags. The provider connection and publication gates are unchanged. Keep this draft separate from #288 until the two roadmap entries and changelists are reconciled.

## Verification

205 tests passed. In a separate integration checkout with #288 and its unpublished recovery case, the seven Studio and authoring suites went from 201 passed and one parser failure to 207 passed with the five new tests included. All provider responses were simulated.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_authoring.py packages/pipeline/tests/test_org_authoring.py packages/pipeline/tests/test_feedback_review.py packages/pipeline/tests/test_injector.py packages/pipeline/tests/test_policy_preview_frontmatter.py
```
