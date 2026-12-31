## Summary

Give two studio owners a way to rehearse an organization pack transfer and compare how it behaves on each side, without sharing their own policies. Refs [#104](https://github.com/Reality-Rode/core/issues/104).

## Changes

- [`packages/pipeline/src/pipeline/pack_rehearsal.py:L69-L110`](https://github.com/Reality-Rode/core/blob/feat/pack-rehearsal-104/packages/pipeline/src/pipeline/pack_rehearsal.py#L69-L110) describes how each installed pack item behaves on one installation. It uses the pack's original IDs and never names a local definition or completion hook.
- [`packages/pipeline/src/pipeline/pack_rehearsal.py:L113-L143`](https://github.com/Reality-Rode/core/blob/feat/pack-rehearsal-104/packages/pipeline/src/pipeline/pack_rehearsal.py#L113-L143) lists items that are missing, not ready or behave differently for the recipient. Guidance from either owner's own library always prevents a match.
- [`packages/pipeline/tests/test_pack_rehearsal.py:L1-L261`](https://github.com/Reality-Rode/core/blob/feat/pack-rehearsal-104/packages/pipeline/tests/test_pack_rehearsal.py#L1-L261) rehearses a transfer between two separate installations with synthetic content.
- [`docs/organization-packs.md`](https://github.com/Reality-Rode/core/blob/feat/pack-rehearsal-104/docs/organization-packs.md#rehearse-a-transfer-with-another-owner) gives both owners the steps, and says that a completed import has no undo.

## Why

An import can succeed and still behave differently, because the recipient renames definitions and has policies of their own. Owners had no way to see that without sharing private files.

## Subsystem Impact

This adds a local command, `python -m pipeline.pack_rehearsal`. It imports nothing, runs no workflow and calls no model. Export and import are unchanged.

## Verification

On Linux with Python 3.12, with synthetic content only:

- The 5 new tests pass. They cover preview, cancel, path approval, conflicting IDs, an unsupported pack version, a missing requirement, a local exclusion and rollback after a failed write. Refused and failed imports leave the recipient's files byte-for-byte unchanged.
- 32 existing pack and transfer tests pass.
- A code review reported six possible problems. Five are fixed and tested, including local policies that could hide behind equal counts and files saved by Windows PowerShell. The sixth needed no change, because a role's listed restrictions come only from its own card.

## Remaining work

One person wrote both sides of this rehearsal. Issue #104 stays open until a second owner repeats it on their own installation and both owners record their assessment.
