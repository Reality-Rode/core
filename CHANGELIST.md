## Summary

Check that saved creative examples stay in their project, stay withdrawn after a restart, and measure how well recall finds them. Refs [#99](https://github.com/Reality-Rode/core/issues/99). Recording owner consent is not included yet.

## Changes

- [`packages/pipeline/tests/test_creative_memory.py:L320-L357`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/tests/test_creative_memory.py#L320-L357) saves, recalls and withdraws the same pair in two projects. Every step runs in a new process.
- [`packages/pipeline/src/pipeline/creative_memory_checks.py:L27-L44`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/creative_memory_checks.py#L27-L44) holds six synthetic examples and six questions, including one unrelated topic.
- [`packages/pipeline/src/pipeline/creative_memory_checks.py:L99-L122`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/src/pipeline/creative_memory_checks.py#L99-L122) counts relevant results, misses and false matches, and adds this as a third check.
- [`packages/pipeline/tests/test_creative_memory.py:L360-L374`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/packages/pipeline/tests/test_creative_memory.py#L360-L374) fails if other harness, integration or dashboard code names the example store or the operator command.
- [`docs/plans/game-dev-studio.md`](https://github.com/Reality-Rode/core/blob/feat/memory-consent-99/docs/plans/game-dev-studio.md#save-a-reviewed-example) states the results and their limits.

## Why

Withdrawal and isolation were tested inside one process, and nobody had measured what recall returns. Both are needed before anyone decides on automated use.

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

Checks, tests and docs only. Saving, recalling and withdrawing examples behave as before.

## Verification

On Linux with Python 3.12, with synthetic records only:

- Full pipeline test suite: 2,989 passed, 12 skipped.
- All three creative memory checks passed.
- A separate code review found that the reader test missed indirect readers. It now also covers the operator command, integrations, scripts and the dashboard.

## Remaining work

- Record owner permission for each example, once the owner decides what counts as permission.
- Have an independent person score recall on unseen examples.
- The owner then accepts or rejects the results. Automated use stays off until then.
