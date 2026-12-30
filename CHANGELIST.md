## Summary

Setup and operating instructions no longer assume a D drive or a particular folder layout.

## Changes

- `README.md` clones into a folder chosen by `$rrRoot`, under the user's home folder by default.
- Commands in `docs/experiment-loop.md`, `docs/folder-access.md`, `docs/plans/game-dev-studio.md` and `docs/plans/studio-benchmarks.md` use variables or named placeholders.
- A comment in `packages/pipeline/src/pipeline/session_hook.py` no longer names a local path. No code behavior changes.

## Verification

- A search of the product code found no fixed drive paths that it depends on. The remaining matches are test data, example text in the dashboard and system fallbacks for Windows and Edge.
