## Summary

A role can now say which provider and model its owner prefers, for every job or only small ones. RealityRode tells each session about a difference, can refuse it, and records what was used. Refs #209.

## Changes

- `knowledge/provider_preferences.py` defines and checks the new role field `provider_preferences`. An unknown provider or a badly formed model is refused.
- `provider_preference.py` compares the preference with the session's provider, and after the work with the model that the application reported.
- `session_hook.py` checks it at admission, handoff, role change and rework. A difference is a warning. With `require: true` the step is refused unless an exception with a reason is given.
- A session also learns which other roles in its workflow belong to another provider, and `suggest-role` names the preferred one.
- The Organization Manager has a new `org-edit prefer` operation. It previews or stages one decision as a proposal for each affected role. It also recognizes requests such as "send Grok the code reviews and small coding jobs".
- Claude Code and Codex role agents use the preferred model. An agent is checked for its own role, not for the one that its text suggests.
- The dashboard's session details show the preference, and organization packs keep it.
- `docs/organization-manager.md` explains the field and its limits.

## Why

A decision such as "Grok does the code reviews" stayed in the chat where it was made. Later sessions did not know it, and nothing reported when it was not followed.

## Subsystem Impact

Role definitions, session admission and the Organization Manager. Roles without a preference work as before, and no shipped role has one.

- The preference is in the role, not in a file for the organization. It then uses the existing proposals, order and approval, and can be moved later.
- A small job is one whose assigned files are all named and at most `max_files`. Without assigned files the size is unknown, and the rule is only mentioned.
- `grok` and `grok-build` now mean the provider `xai`.

Not included: managed workflow runs do not check preferences, and RealityRode can't see whether a provider is set up or has usage left. An exception is a recorded note, not a security check.
