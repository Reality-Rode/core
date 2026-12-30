## Summary

Work package CC-10 of the Claude Code compatibility plan, offline parts. Studio's desktop worker can draft through the operator's installed Claude Code. The interface to choose it comes with CC-11.

## Changes

- `packages/pipeline/src/pipeline/studio_providers/claude_cli.py` adds the `claude-local` connection. It runs one request at a time with tools, project instructions, personal hooks and MCP servers off, and refuses the reply if Claude Code reports otherwise.
- The connection reports who pays, a subscription or an API key. It never reads a sign-in token, and ignores keys and gateways in personal settings.
- Plan, draft, refine and Shadowing accept the connection. The copy and paste path is unchanged.
- The dashboard server sends `claude-local` requests to the Studio worker.

## Verification

- `tests/test_studio_claude_cli.py` uses a scripted program. `tests/claude_code/test_studio_drafting_cli.py` runs the real CLI offline with planted settings.
- Not run: a live draft with a real account. That needs the owner's approval and a spending limit.
