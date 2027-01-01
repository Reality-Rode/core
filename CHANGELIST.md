## Summary

Staged proposals in Studio now have order numbers. Policies come first, then the roles that use them, then the workflows that use those roles, and a proposal can't be approved before what it needs. Closes #203.

## Changes

- `proposal_order.py` works out the order from the staged documents each time. Only the owner's own moves are saved, in `knowledge/proposals/order.json`.
- A role that requires a proposed policy, and a workflow that uses a proposed role, can now be staged and wait for review together. This also works for drafts from the Organization Manager.
- The service refuses a proposal that waits for another one, or that needs something neither live nor proposed, and names it. It checks this while it holds the approval lock, so Studio, bulk approval, phone approval and the command line follow the same rule.
- Studio shows the number, what a proposal waits for and whether it needs another look. Arrows move a proposal, but not ahead of something it needs.
- Bulk approval follows the order. If one is held back or fails, those that need it are not approved and the others continue.
- A role is tested together with the proposed policies it adds.
- The phone page lists proposals by number and holds back a proposal that is blocked or out of date.
- A workflow proposal whose role was discarded, or is not active yet, can still be opened and discarded. It shows why it can't be approved.
- `pipeline.authoring list` includes each staged proposal's `order`, and `pipeline.authoring order` moves one.
- `docs/policy-review.md` explains the order.

## Why

Proposals had no order and did not know about each other. The owner had to work out which one to approve first, and a workflow could not wait for review together with its new role.

## Subsystem Impact

Proposal authoring, Organization Manager and the approval screens.

- An edit to a live role goes before a policy that will be attached to it. Otherwise the older edit would take the policy off again.
- A reviewed policy change goes before a change to a role that uses it, because it is tied to that exact role.
- A new policy can't be attached to a role that is still a proposal. The message says to add it to that role's required policies instead.
- Proposals that don't need each other can still be approved in any order.
- In a team's own view, a new workflow can only use the team's live roles. Use **All teams** for a workflow with a proposed role.
- Studio's AI drafting still offers only live roles.
- Proposals staged before this change are numbered without being staged again.
