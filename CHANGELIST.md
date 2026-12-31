## Summary

Compare a role or policy before and after a Shadowing interview on decisions the interview never used, and restore the earlier version through normal review. Refs [#103](https://github.com/Reality-Rode/core/issues/103).

## Changes

- [`packages/pipeline/src/pipeline/shadow_replay.py:L138-L169`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/packages/pipeline/src/pipeline/shadow_replay.py#L138-L169) seals the owner's expected choices, the current definition and a digest of every other definition in the organization. It refuses a decision that repeats a curated interview question or a saved example.
- [`packages/pipeline/src/pipeline/shadow_replay.py:L221-L238`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/packages/pipeline/src/pipeline/shadow_replay.py#L221-L238) shows both versions as A and B, without the expected choices or which is newer.
- [`packages/pipeline/src/pipeline/shadow_replay.py:L253-L305`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/packages/pipeline/src/pipeline/shadow_replay.py#L253-L305) reports regressions, rules that reach too far, uncertainty, unneeded escalations and forbidden choices. Answers count only for the text that was judged.
- [`packages/pipeline/src/pipeline/shadow_replay.py:L308-L318`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/packages/pipeline/src/pipeline/shadow_replay.py#L308-L318) confirms whether the frozen version is live and names any other definition that changed.
- [`packages/pipeline/src/pipeline/shadow_replay.py:L321-L338`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/packages/pipeline/src/pipeline/shadow_replay.py#L321-L338) stages the frozen text as a proposal for the owner to review.
- [`packages/pipeline/src/pipeline/authoring.py:L1337-L1338`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/packages/pipeline/src/pipeline/authoring.py#L1337-L1338) refuses to promote a restore if someone edited the definition after it was staged.
- [`packages/pipeline/tests/test_shadow_replay.py:L1-L281`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/packages/pipeline/tests/test_shadow_replay.py#L1-L281) covers the flow in disposable organizations.
- [`docs/plans/shadowing.md`](https://github.com/Reality-Rode/core/blob/feat/shadow-replay-103/docs/plans/shadowing.md#test-a-revision-on-unseen-decisions) gives the steps and file formats.

## Why

An interview can fit the examples it asked about and make other decisions worse. The owner had no way to check that before promoting, and no direct way back afterwards.

## Subsystem Impact

This adds a local command, `python -m pipeline.shadow_replay`. It calls no model and changes no definition by itself. Other proposals are unaffected. Records stay in the organization's private data folder.

## Verification

On Linux with Python 3.12, with synthetic decisions only:

- The 14 new tests pass. One runs freeze, draft, review, promotion, replay and restore. The revision IDs match, the decisions repeat, and a neighboring organization and all other definitions are byte-for-byte unchanged.
- In that run a broad example improved one decision and broke a similar one, and the report caught it. The narrower example held on all three.
- 170 existing authoring and Shadowing tests pass.
- A code review found six problems, including answers that could be credited to the wrong version and a restore that could overwrite a later edit. All six are fixed and tested.

## Remaining work

A fixed rule made the test decisions, so this shows that the comparison and restore work. It does not show that Shadowing improves a real role. Issue #103 stays open for a replay on decisions a studio director labels beforehand.
