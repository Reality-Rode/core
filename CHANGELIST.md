## Summary

A session no longer gets an unrelated Guide because its task contains words such as "the" and "for".

## Changes

- [`packages/pipeline/src/pipeline/guide_library.py:L453`](https://github.com/Reality-Rode/core/blob/fix/guide-matching/packages/pipeline/src/pipeline/guide_library.py#L453) ignores more common words when it matches a task with published Guides.
- [`packages/pipeline/tests/test_guide_session.py:L109`](https://github.com/Reality-Rode/core/blob/fix/guide-matching/packages/pipeline/tests/test_guide_session.py#L109) checks a code review that shares only common words with a sculpting Guide, and an art review that should still get it.
- [`docs/guides.md:L21`](https://github.com/Reality-Rode/core/blob/fix/guide-matching/docs/guides.md#L21) says that common words don't count.

## Why

The list of ignored words held none with three letters. Two shared words were enough for a match, so a code review received a guide on character sculpting.

## Subsystem Impact

Only the automatic suggestion at the start of a session or workflow step changes. Links from roles, policies and workflow steps, saved progress and an agent's own search stay the same. The list is English only.

## Verification

The new test fails without the change and passes with it. All 28 Guide library, session, image and workflow tests pass on Linux.
