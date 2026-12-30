## Summary

Work package CC-01 of the [Claude Code compatibility plan](docs/plans/claude-code-compatibility.md). A Claude session now gets a Claude model suggestion instead of another provider's model.

## Changes

- `packages/pipeline/src/pipeline/injector.py` treats `claude`, `claude-code` and `anthropic` as one provider. A requested provider without a hint now gets none.
- `packages/pipeline/src/pipeline/session_hook.py` returns `model_hint_source`, which is `exact`, `fallback` or `none`.
- `knowledge/roles/` and both starter templates suggest a Claude model for every role. The templates also list the xAI and OpenAI models already used by the matching roles.
- `packages/pipeline/tests/` covers the names, the hint source and every shipped role.
- `docs/plans/claude-code-compatibility.md` adds the plan.

## Verification

- The pipeline suite was run on Windows. One test expected the old hint list and was updated. `test_distinct_live_clients_for_both_starters` failed during the parallel run and passed when run alone.
