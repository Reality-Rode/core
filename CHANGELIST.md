## Summary

Refs #296. Run the legacy commit subject test on Windows and check that Git stored the intended non-UTF-8 message.

## Changes

- [`packages/pipeline/tests/test_session_commits.py:L168-L182`](https://github.com/Reality-Rode/core/blob/fix/296-portable-git-subject-test/packages/pipeline/tests/test_session_commits.py#L168-L182) passes the message through standard input and inspects the raw commit before checking attribution.
- [`docs/roadmap.md:L20`](https://github.com/Reality-Rode/core/blob/fix/296-portable-git-subject-test/docs/roadmap.md#L20) and [`docs/roadmap.md:L58`](https://github.com/Reality-Rode/core/blob/fix/296-portable-git-subject-test/docs/roadmap.md#L58) record the regression checks and remaining work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/fix/296-portable-git-subject-test/CHANGELIST.md#L1-L21) records the scope and verification for this draft.

## Why

Windows converts subprocess arguments to text before running Git. Passing a non-UTF-8 byte string in the argument list raised a decoding error before the test could exercise attribution.

## Subsystem Impact

Only the disposable test fixture changes. The encoding setting applies to a single Git command. Existing attribution and count assertions remain intact.

## Verification

The original test failed on Windows at 484c8fc with a UnicodeDecodeError. All 21 tests in the module passed after the fix.

Run at the checkout root in PowerShell with the development environment’s Python.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short packages/pipeline/tests/test_session_commits.py
```
