## Summary

Pull requests that RealityRode opens when a workflow finishes now start as drafts.

## Changes

- [`packages/pipeline/src/pipeline/pr_changelist_hook.py:L581-L594`](https://github.com/Reality-Rode/core/blob/fix/completion-hook-draft-prs/packages/pipeline/src/pipeline/pr_changelist_hook.py#L581-L594) passes `--draft` when the completion hook creates a pull request. Updating an existing pull request leaves its draft or ready state alone.
- [`packages/pipeline/tests/test_pr_changelist_hook.py:L283-L398`](https://github.com/Reality-Rode/core/blob/fix/completion-hook-draft-prs/packages/pipeline/tests/test_pr_changelist_hook.py#L283-L398) checks that new pull requests are drafts, that existing ones keep their state and that a repository without draft support gets a clear error.

## Why

A workflow can finish before reviews and checks do. A pull request opened as ready can then be merged too early, by a person or by automation.

## Subsystem Impact

The workflow completion hook. Nothing else in the repository depends on the pull request being ready.

Some repositories do not support draft pull requests. There, the hook now reports GitHub's error and opens nothing. The session still completes. Open the pull request by hand when it is ready.

## Verification

- `pytest packages/pipeline/tests/test_pr_changelist_hook.py -k "live_mode or dry_run_returns or title_override"`, run in parts, covers the new behavior.
- `pytest packages/pipeline/tests/test_session_hook_completion.py packages/pipeline/tests/test_session_enforcement_hardening.py`: 9 passed.
- GitHub's checks run the full suite.
