## Summary

Keep reviewers and testers from being blamed for verified upstream updates or another implementer’s recorded changes. Unexplained changes still block a read-only turn. Closes #83.

## Changes

- [`packages/pipeline/src/pipeline/git_enforcement.py:L251-L782`](https://github.com/Reality-Rode/core/blob/fix/git-edit-attribution-j7n4/packages/pipeline/src/pipeline/git_enforcement.py#L251-L782) Check the worktree and tracking history for fast-forwards. Keep the full list of changed paths and distinguish external changes from ambiguous ones.
- [`packages/pipeline/src/pipeline/git_attribution.py:L1-L286`](https://github.com/Reality-Rode/core/blob/fix/git-edit-attribution-j7n4/packages/pipeline/src/pipeline/git_attribution.py#L1-L286) Match a bounded sequence of local write records to the reader’s starting and ending file contents and staged state.
- [`packages/pipeline/src/pipeline/session_hook.py:L590-L2660`](https://github.com/Reality-Rode/core/blob/fix/git-edit-attribution-j7n4/packages/pipeline/src/pipeline/session_hook.py#L590-L2660) Capture the actual checked handoff snapshot, pin writer scope at admission or handoff, and record evidence only after successful verification.
- [`packages/pipeline/tests/test_git_attribution.py:L1-L354`](https://github.com/Reality-Rode/core/blob/fix/git-edit-attribution-j7n4/packages/pipeline/tests/test_git_attribution.py#L1-L354) Exercise real Git repositories, overlapping sessions, overwrites, missing evidence and strict enforcement.
- [`docs/roadmap.md:L11-L48`](https://github.com/Reality-Rode/core/blob/fix/git-edit-attribution-j7n4/docs/roadmap.md#L11-L48) Record the outcome for milestone 1 and the next check for ambiguous changes.
- [`CHANGELIST.md:L1-L25`](https://github.com/Reality-Rode/core/blob/fix/git-edit-attribution-j7n4/CHANGELIST.md#L1-L25) Document the behavior, limits and local verification for this fix.

## Why

A shared checkout can advance while someone is reading it. Comparing two Git snapshots reveals what changed, but cannot identify the author. The harness now requires independent Git history for incoming commits or matching records from a separate, scoped writer for worktree edits.

## Subsystem Impact

Ordinary pipeline sessions keep every observed path in `git_check.changed`. Verified paths appear under `external`. Unresolved paths appear under `ambiguous` and retain the edit restriction. Studio and assigned-path enforcement stay strict.

The local session data directory retains up to 16 recent writes per path and 16,384 overall. Checks accept only matching regular files in the same organization and worktree at the same commit. Missing or incomplete evidence, local deletions and links remain unresolved. Existing run records are unchanged.

## Verification

From `packages/pipeline` with sibling package source directories on `PYTHONPATH`

- `python -B -m pytest -q --tb=short -p no:cacheprovider tests/test_git_attribution.py tests/test_watchdog_profiles.py::test_confirming_snapshot_keeps_timeout_diagnostic` — 33 passed. Checked handoff and matching writer edits passed. Unreported reviewer and tester writes, incomplete evidence, and content or index overwrites remained blocked. Multiple upstream fast-forwards passed, including with a later fetch.
- `python -B -m pytest -q --tb=short -p no:cacheprovider tests/test_git_enforcement.py tests/test_session_hook_enforcement.py tests/test_session_enforcement_hardening.py tests/test_watchdog_profiles.py` — 62 passed, including the watchdog regression also exercised above.
