## Summary

Work package CC-11 of the Claude Code compatibility plan. Studio now shows two separate Claude choices, **Claude Code (automatic)** and **Claude chat (copy and paste)**.

## Changes

- AI connections shows whether Claude Code is missing, too old, signed out, on an unsupported account, failing or ready, with one next step.
- Before the first request, the form says what is shared and whether a subscription or a billed API key is used.
- If an automatic request fails, the text stays and Studio offers copy and paste. It never switches by itself.
- Saved copy and paste choices work as before.
- `docs/studio-connections.md` describes both paths.

## Verification

- `npm test` and the type check in `dashboard`.
- `node scripts/claude-connection-smoke.mjs` checks each state in light and dark themes and by keyboard, with synthetic replies.
- Not run: a live draft with a real account. That needs the owner's approval and a spending limit.
