<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Adds a test that runs the real Codex through 13 natural chats in a disposable game project and counts the approval codes that a user would have to send.

## Changes

- `tests/codex_cli/natural_chats.py` builds a throwaway studio, Git project and Codex home for each chat, and plays the messages and their follow-ups. It reports the role after each message, every refusal, the codes and a pass or fail.
- It sends a code as a user would and checks that the approved call then completes.
- `tests/codex_cli/test_natural_chats.py` checks the script's setup, confinement and counting without a network or a sign-in.
- The README in that folder says how to run it.

## Why

The tests replayed hook events and never asked for a role in a person's own words, so they missed that Codex chats started in the wrong role and asked for codes that led nowhere. On the same 13 chats, the version before #277 needed 41 codes. The fix in #277 needs 4.

## Subsystem Impact

- **Tests only.** No product code changes, and the files of the Codex plugin don't change.
- **A live run** is optional, needs a ChatGPT sign-in and uses that plan. CI runs only the offline checks. The reports can hold chat text, so keep them private.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
