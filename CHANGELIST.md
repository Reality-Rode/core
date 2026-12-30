## Summary

Work package CC-08 of the Claude Code compatibility plan. Knowledge proposals now name the application they came from, and tool results are valid JSON.

## Changes

- `packages/knowledge/src/knowledge/mcp_server.py` accepts `--host` and `--provider` and uses them for a proposal's owner, tag and source. Without `--host`, OpenCode is recognized by its client name and other hosts are labeled `unknown`.
- The same file returns JSON text from every tool, marks which tools only read, and tells clients when to search and when to propose.
- `README.md` adds the new options to the Claude Code, Codex and Cursor setup.
- `packages/knowledge/tests/` covers labels, JSON results and a real server process.

## Verification

- `python -B -m pytest -q` passed in `packages/knowledge` and `packages/runtime` on Windows.
- On Windows, the README command connected from Claude Code, run in a separate profile.
