## Summary

Refs [#162](https://github.com/Reality-Rode/core/issues/162). Document the same-role workflow switch defect across four host adapters, compare the candidate fix with the baseline and distinguish CLI evidence from adapter checks.

## Changes

- [`docs/provider-parity.md:L1-L29`](https://github.com/Reality-Rode/core/blob/audit/provider-parity-162/docs/provider-parity.md#L1-L29) Reproduce the false success, record the workflow that stayed saved and compare the original recovery message with the updated guidance.
- [`docs/provider-parity.md:L30-L119`](https://github.com/Reality-Rode/core/blob/audit/provider-parity-162/docs/provider-parity.md#L30-L119) Compare host versions, evidence and known gaps. Include Grok Build and the later session, delegation and approval changes.

## Why

The shared switch handler accepted a different workflow while reporting the old one. Testing one client could miss the same failure in three others. A correction can also reject the switch correctly but still tell users to recover through the wrong client.

## Subsystem Impact

Documentation only. The existing contributor rule already asks for a cross-provider check. Product fixes belong to [#280](https://github.com/Reality-Rode/core/issues/280), [#281](https://github.com/Reality-Rode/core/issues/281) and [#282](https://github.com/Reality-Rode/core/issues/282).

## Verification

- `python -B -m pytest -p no:cacheprovider -q -s --tb=short test_host_switch.py` with a disposable fixture following the documented procedure reproduced the false success in all four adapters at `06235f5`. With `EXPECT_REFUSAL=1`, all four rejected the request at `a26d272` and in a disposable merge with `fdfbd81`. The same-workflow controls succeeded. Three adapters initially received Codex-specific recovery guidance.
- Repeating with `test_host_guidance.py` at `7f61e18` passed on all four adapters. The updated response explained local and managed recovery without recommending a different client. The separate `test_two_checkouts.py` fixture passed eight route checks at `fdfbd81`. Together these fixtures passed all 12 cases in a disposable merge of those revisions. The owner of #280 has the results.
- From `packages/pipeline` on the combined candidate, `python -B -m pytest -q --tb=short tests/test_codex_local_workflow.py tests/test_team_repositories.py tests/test_team_directories.py` passed 15 cases at `a26d272` with `fdfbd81` and 17 at `7f61e18` with `fdfbd81`. Only the per-branch changelist conflicted during integration.
- A local table and link check verified 176 host cells across 45 rows, the relative links and the contributor rule. `git diff --check` passed.
- From `packages/pipeline` at `06235f5`, `python -B -m pytest -q --tb=line tests/test_claude_hook.py tests/test_codex_hook.py tests/test_opencode_hook.py tests/test_grok_hook.py tests/test_native_handoff.py tests/test_managed_providers.py tests/test_studio_connections.py tests/test_studio_provider_gemini.py` passed 496 tests. The same command with `tests/test_game_studio_org.py::test_codex_ticket_assignment tests/test_game_studio_org.py::test_codex_agents_need_both_roles_to_allow_edits tests/test_edit_requests.py tests/test_needless_codes.py` passed 405 tests. These runs used offline fixtures. Live CLI and account checks were outside this run.
