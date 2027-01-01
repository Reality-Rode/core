## Summary

Approving an older role edit no longer silently removes a policy that was added to the role after the edit was staged. Part of #203.

## Changes

- Staging records which version of the live document a proposal was based on (`staged_base` in `authoring.py`).
- If the live document has changed since, the service refuses approval unless the caller passes the revision of the difference that was reviewed.
- Studio now always sends the revision it showed. Bulk and phone approval hold a changed proposal back and ask the owner to open it in Studio.
- A role edit that drops a required policy now has a warning that names the policy.
- `promote --id <id> --revision <revision>` works for ordinary proposals on the command line, as it already did for policy revisions.
- `docs/policy-review.md` explains what to do when the live version changed first.

## Why

A proposal holds the whole document. Staging a role edit, approving a new policy for that role, then approving the older edit replaced the role with a copy that lacked the policy. Both approvals succeeded with no warning.

## Subsystem Impact

Proposal authoring and the approval screens. Chat and Organization Manager proposals already had their own check and are unchanged. Proposals staged before this change have no recorded version, so a later approval that wrote the same document marks them as changed. An edit made to the live file by hand is not noticed for those older ones.
