## Summary

Codex sub-agents that start with a clean context no longer get an inherited-history warning. Real forks, including forked sub-agents, are still flagged. Closes [#147](https://github.com/Reality-Rode/core/issues/147).

## Changes

- [`packages/pipeline/src/pipeline/watchdog.py:L142-L158`](https://github.com/Reality-Rode/core/blob/fix/inherited-history-147/packages/pipeline/src/pipeline/watchdog.py#L142-L158) decides from the log's own `forked_from_id`. Being a sub-agent no longer counts as inherited history.
- [`packages/pipeline/src/pipeline/watchdog.py:L318-L323`](https://github.com/Reality-Rode/core/blob/fix/inherited-history-147/packages/pipeline/src/pipeline/watchdog.py#L318-L323) gives no warning when the log's metadata is missing or damaged. If nothing else is wrong, the reason reads "within limits; inherited history unknown". If there is another warning, its reason is left as it was, because the dashboard compares that text exactly.
- [`packages/pipeline/tests/test_watchdog_profiles.py`](https://github.com/Reality-Rode/core/blob/fix/inherited-history-147/packages/pipeline/tests/test_watchdog_profiles.py) covers a main session, a clean sub-agent, a fork, a forked sub-agent and four unreadable records.

## Why

Every Codex sub-agent was warned about, so the warning said nothing about the ones that really carried a parent's history.

## Subsystem Impact

Watchdog verdicts for Codex sessions only. Damaged metadata on a log's first line no longer discards that log's token count.

## Verification

- Codex 0.115.0, 0.125.0 and 0.180.0 were run offline against a scripted local model, once with a clean sub-agent and once with one that inherited history. In 0.180.0 both versions of its sub-agent tool were tried. Only the sub-agents that inherited history had `forked_from_id`, and only their logs contained the parent's text.
- Full pipeline suite on Linux with Python 3.13: 3,093 passed, 21 skipped, 2 failed. Both failures are Claude Code tests that cannot run as root, which this container uses. After a small fix from review, the watchdog and usage tests were run again and passed. GitHub's checks run the full suite on the final code.
- A code review found that an edit in the same update hid the "unknown" note. It is fixed and tested.
- The policy case gate passed.
- Not checked: logs from the owner's own computer.
