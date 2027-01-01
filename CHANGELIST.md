## Summary

A chat's name or title is no longer lost when the computer is busy. Follow-up to #237.

## Changes

- `chat_signals.py` waits up to 5 seconds for its turn to save a name or title. Before, it gave up after 1 second and nobody was told. A chat's wait keeps the limit of 1 second, because Codex shows its permission prompt only after that hook.

## Why

On a busy Windows computer, two updates to the same chat's name came at the same moment and one was lost. It happened once in 40 runs. The limit of 1 second is the likely cause, but the failed run did not say so.

## Subsystem Impact

The names of chats on the Projects page, in all four applications. A hook that ends a reply can take up to 5 seconds longer if another program keeps the lock. That is rare.

## Testing

- A new test keeps the lock for 2 seconds and then finds the name saved. Without the fix it fails.
- The test for a lock that stays held still ends in time.
- All tests of `test_chat_signals.py` passed on Linux. The full suite was left to GitHub.
