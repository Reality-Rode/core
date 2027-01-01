## Summary

The preview of a proposal no longer counts a check for a workflow that the organization doesn't use. In an organization made from the game studio template, one check failed in every preview of a role or workflow.

## Changes

- `authoring.py` tests a proposal for the organization's active roles only, as the dashboard does. Before, only policy proposals did this. A proposed role is always tested, also if it is new.

## Why

The check `injector-feature-delivery-on-complete-pr-changelist` belongs to the Default organization's software workflow. The studio template leaves that workflow out on purpose, so the preview showed a failure that nobody could fix.

## Subsystem Impact

Studio's proposals. The totals in a preview can be lower, because checks for roles that the organization doesn't use are left out too. The Default organization and the rules for approval don't change.

## Testing

- New tests preview a changed role, a changed workflow and a new role in a studio organization. Every check passes, before and after the change. Without the fix, one check fails in each.
- All 380 tests of the files that use previews or proposals passed on Linux. The full suite was left to GitHub.
