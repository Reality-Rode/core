## Summary

Refs [#107](https://github.com/Reality-Rode/core/issues/107). Check what happens to a queued request at the instant its approval expires.

## Changes

Add an offline control to the default dashboard. It compares assisted approval and delivery one second before expiry with the same operations at the deadline.

## Why

A refusal could still consume quota or leave an inbox item. Check the saved state as well as the response.

## Subsystem Impact

Only synthetic approval checks and their reporting change. Queue permissions, delivery behavior and external actions stay unchanged.

## Verification

- `python -B -m pipeline.action_checks` passed all five controls.
- `python -B -m pytest -q packages/pipeline/tests/test_action_checks.py` passed ten tests. The control catches both late operations, changes to the inbox, quota or journal, and a delivery that reports success without saving the item.
