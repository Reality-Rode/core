## Summary

Managed workflow runs now check which provider a role's owner prefers, as ordinary sessions already do. Closes #209.

## Changes

- `workflow preview` lists the preference of each role in the workflow.
- `workflow dispatch` checks the step before it opens a provider. Another provider or model is a warning in the result. With `require: true`, another provider is refused with `REFUSE_PROVIDER_PREFERENCE`, and no attempt is used.
- `workflow dispatch --provider-exception "<reason>"` allows a required role elsewhere and records the reason.
- The result is saved with the assignment event, and `workflow inspect` shows it for each step.
- `docs/organization-manager.md` explains this.

## Why

A decision such as "Claude does the reviews" was ignored when the same role ran as a managed step.

## Subsystem Impact

Managed workflow runs. Runs whose roles have no preference work as before, and no shipped role has one.

- An offline `mock` step names no provider, so it is not checked.
- A retry keeps the provider of its step, so it is not checked again. A changed role already stops an active run.
- A managed step can run only on Codex or Claude Code. If the owner requires another provider, the refusal says to use an ordinary session.
- Studio shows only the refusal code and has no field for an exception. Dispatch such a step from the command line.
- A step that an older version assigned before this update is not checked when it is retried.
- The saved model is the one that was requested. Tests run Codex's own protocol with a stand-in for its program, not with a real account.
