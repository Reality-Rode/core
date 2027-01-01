## Summary

Named organizations now get cost estimates. Their token use was counted, but the cost stayed empty, because the daily price lists are saved only for the default organization.

## Changes

- [`packages/pipeline/src/pipeline/economics.py:L27`](https://github.com/Reality-Rode/core/blob/fix/org-price-lists/packages/pipeline/src/pipeline/economics.py#L27) reads each provider's published prices from the organization's own folder or the default organization's. The newest price of each model wins. An organization's own price now also applies to Claude and Gemini models when it is saved without the provider's name. It is never mixed with published prices, so without cache write prices the cost of a Claude session that writes to the cache is unknown.
- [`packages/pipeline/src/pipeline/usage.py:L207`](https://github.com/Reality-Rode/core/blob/fix/org-price-lists/packages/pipeline/src/pipeline/usage.py#L207) uses those prices for the token ledger, and names their source and date on the page.
- [`packages/pipeline/src/pipeline/export_ui.py:L130`](https://github.com/Reality-Rode/core/blob/fix/org-price-lists/packages/pipeline/src/pipeline/export_ui.py#L130) does the same for routed runs.
- [`docs/reviewed-routing.md`](https://github.com/Reality-Rode/core/blob/fix/org-price-lists/docs/reviewed-routing.md) says which prices are shared.

## Why

On Benjamin's computer, three RTS Studio sessions showed tokens but no cost. That organization has no price list, and the updater never writes one there.

## Subsystem Impact

Pipeline exports only. Only published list prices are shared. An organization's own prices in `routing-prices.json` stay with that organization and still come first. Review experiments still read prices only from their own organization.

## Verification

On Linux with Python 3.13:

- On the first version of this change, `pytest packages/pipeline/tests`: 4,067 passed, 72 skipped, 9 failed. The same 9 fail without the change, because this container runs as root and lacks some packages. `test_injection_ci_gate.py` and `test_run_cases.py` could not be loaded here for the same reason.
- Level with `main` at aee5025, after the review fixes: the related tests pass (pricing, usage, routing, exports and live catalog).
- A new test collects a named organization's usage and gets the hand-worked cost. It fails without the fix. Another checks that the newest list is used, that an organization's own prices come first and that another organization's own prices are never read.
- Not checked: the dashboard on screen, and Benjamin's own records with this version. The current formula gives a cost for each of the three sessions when it is given the default organization's list.
- Separate code reviews found cases where the wrong price won. All are fixed and tested, except one that is intended and now documented: an organization's own price without `max_prompt` applies to prompts of any length.
