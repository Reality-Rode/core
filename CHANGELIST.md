## Summary

Save a creative example only with its named owner's permission for that exact pair, and check that examples stay in their project, stay withdrawn after a restart, and can be found. Refs [#99](https://github.com/Reality-Rode/core/issues/99).

## Changes

- [`packages/pipeline/src/pipeline/creative_memory.py:L73-L94`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/creative_memory.py#L73-L94) requires a permission record that names the plan, pair, owner, date and use. The owner must be the example's own owner. The only accepted use is reading by an authorized operator.
- [`packages/pipeline/src/pipeline/creative_memory.py:L293-L315`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/creative_memory.py#L293-L315) lists earlier examples that have no permission, which recall now hides, and adds permission to one at a time.
- [`packages/pipeline/src/pipeline/studio_memory.py`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/studio_memory.py) reads the permission from the context file and adds the `pending` and `permit` commands.
- [`packages/pipeline/tests/test_creative_memory.py:L329-L366`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/tests/test_creative_memory.py#L329-L366) saves, recalls and withdraws the same pair in two projects. Every step runs in a new process.
- [`packages/pipeline/src/pipeline/creative_memory_checks.py:L28-L45`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/creative_memory_checks.py#L28-L45) holds six synthetic examples and six questions, including one unrelated topic.
- [`packages/pipeline/src/pipeline/creative_memory_checks.py:L105-L128`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/creative_memory_checks.py#L105-L128) counts relevant results, misses and false matches.
- [`packages/pipeline/src/pipeline/creative_memory_checks.py:L154-L172`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/creative_memory_checks.py#L154-L172) checks that a missing, mismatched or automated permission is refused.
- [`packages/pipeline/tests/test_creative_memory.py:L369-L383`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/tests/test_creative_memory.py#L369-L383) fails if other harness, integration or dashboard code names the example store or the operator command.
- [`docs/plans/game-dev-studio.md`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/docs/plans/game-dev-studio.md#save-a-reviewed-example) explains permission, earlier examples and the retrieval results.

## Why

The owner chose to record permission for each pair. Before this, the operator ticked one box and nothing recorded who agreed. Withdrawal and isolation were tested inside one process, and nobody had measured what recall returns.

## Results

| Measure | Count |
| --- | --- |
| Relevant examples | 6 |
| Found | 5 |
| Missed (saved under another topic name) | 1 |
| False matches (same topic, different question) | 1 |
| Returned for the unrelated topic | 0 |

One author wrote the examples and the expected answers, so this does not replace independent scoring.

## Subsystem Impact

Saving or replacing an example now needs a permission record. Examples saved earlier disappear from recall until permission is added, and can still be withdrawn. An older checkout refuses to open a private file that this version has written with permission. No saved file changes just by updating.

## Verification

On Linux with Python 3.12, with synthetic records only:

- Full pipeline test suite before the last review and updates from `main`: 3,005 passed, 12 skipped.
- A separate code review then found that one permission could be reused for another pair, and that the list of waiting examples did not show whom to ask. After fixing both, the 64 tests for creative memory, its checks, its command and the dashboard check names passed. GitHub's checks run the full suite on the final code.
- An earlier review found that the reader test missed indirect readers. It now also covers the operator command, integrations, scripts and the dashboard.

Not run: real saved examples.

## Remaining work

- Have an independent person score recall on unseen examples.
- The owner then accepts or rejects the results. Automated use stays off until then.
