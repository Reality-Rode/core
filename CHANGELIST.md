## Summary

The pull request policy now says to open every pull request as a draft and mark it ready only when it is safe to merge.

## Changes

- [`knowledge/policy-pr-changelist.md:L36-L43`](https://github.com/Reality-Rode/core/blob/feat/policy-draft-prs/knowledge/policy-pr-changelist.md#L36-L43) adds a "Draft Until Ready" section. It covers when to mark a pull request ready, when to keep it a draft, how to return it to draft and what to do where drafts are unavailable.
- [`templates/base-software-dev/knowledge/policy-pr-changelist.md:L36-L43`](https://github.com/Reality-Rode/core/blob/feat/policy-draft-prs/templates/base-software-dev/knowledge/policy-pr-changelist.md#L36-L43) adds the same section to the software development starter team, so the two copies stay identical.

## Why

Some teams merge ready pull requests automatically. An unfinished pull request that is not a draft can then be merged before its reviews and checks are done.

## Subsystem Impact

Knowledge and role instructions. The coordinator role receives this policy. Organizations that already exist keep their own copy. No code changes.

The completion hook opens new pull requests as ready today. A separate pull request changes that. This policy is correct with or without it, because the hook leaves an existing draft alone.

## Verification

- `pytest packages/pipeline/tests/test_pr_changelist_wiring.py packages/knowledge/tests`: 77 passed.
- Built the coordinator's instructions from both copies. The new section is included. The tester's instructions, checked as a comparison, do not include it.
