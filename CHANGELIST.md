## Summary

When several sessions share a checkout, each one now answers only for its own changes. A change that another session recorded is credited to that session, for every role and in Studio. A change with no known author is reported as unknown, apart from a proven violation. Admission warns when other sessions use the same checkout. Fixes [#148](https://github.com/Reality-Rode/core/issues/148).

## Changes

- [`docs/plans/shared-checkout-attribution.md:L1`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/docs/plans/shared-checkout-attribution.md#L1) is the short design: the rules, the warning and the limits.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L763-L806`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/git_enforcement.py#L763-L806) applies recorded evidence to sessions that may edit and to Studio, with Studio's passive Git commands.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L674-L694`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/git_enforcement.py#L674-L694) separates changes that the session reported (`declared`) from changes by an unknown author (`ambiguous`). Both still fail the record.
- [`packages/pipeline/src/pipeline/git_attribution.py:L32`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/git_attribution.py#L32) lets every session with assigned paths leave evidence, not only the implementer.
- [`packages/pipeline/src/pipeline/git_attribution.py:L122`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/git_attribution.py#L122) understands a reported path however it is written, so that a session can't be excused for a change it reported.
- [`packages/pipeline/src/pipeline/git_attribution.py:L336`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/git_attribution.py#L336) remembers an overwrite of recorded work, so that the writer repeating its record does not hide it.
- [`packages/pipeline/src/pipeline/session_hook.py:L3055`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/session_hook.py#L3055) still saves evidence when only unknown changes failed the record. Otherwise two unfinished sessions could never clear each other.
- [`packages/pipeline/src/pipeline/session_hook.py:L408`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/session_hook.py#L408) finds other sessions in the same checkout, and [`packages/pipeline/src/pipeline/claude_hook.py:L309`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/src/pipeline/claude_hook.py#L309) passes the warning on in Claude Code.
- [`packages/pipeline/tests/test_shared_checkout.py:L1`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/tests/test_shared_checkout.py#L1) runs two and three sessions at once, in the default and a Studio organization. Two expectations in [`packages/pipeline/tests/test_git_attribution.py:L139`](https://github.com/Reality-Rode/core/blob/fix/shared-checkout-blame/packages/pipeline/tests/test_git_attribution.py#L139) and the test of unproven edits changed, because unknown and reported changes are now separate.

## Why

The Git check compares the whole checkout, so a session failed for files that others had changed.

## Subsystem Impact

Git enforcement, records, handoffs and admission, for every provider and organization.

- An unfinished session has left no evidence, so its changes stay unknown and other records fail until it records. Commits, deletions and sessions without assigned paths also leave no evidence. Separate worktrees are still the best protection.
- Evidence rests on what sessions report. If a writer repeats its record right after another session overwrote the file, and that session has not recorded or tried to hand off yet, the overwrite is credited to the writer. The check can't tell this from a real second edit.

This is stacked on [#173](https://github.com/Reality-Rode/core/pull/173) and stays a draft until that is merged.

## Verification

On Linux with Python 3.13:

- `pytest -n4` in `packages/pipeline`, on this branch with the three below it: 3,346 passed, 20 skipped, 8 failed. The same 8 tests fail on `main` in this environment without the change.
- `python -m pipeline.ci_gate`: passed.
- An independent review ran its own scenarios three times. It found ways to excuse an overwrite or a reported write, and documentation sessions that could never clear each other. These are fixed and tested, and the last review found nothing blocking.
