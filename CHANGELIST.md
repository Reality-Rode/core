<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Starting a chat in a project with many saved sessions now takes about half as long. In one such project, RealityRode's part fell from about 9 seconds to about 5. In Codex, the plugin's own check also works under roles that may not edit. GPT-6.3 Astra wrote the code, and Claude reviewed it.

## Changes

- The check for other sessions in the same checkout keeps a small cache, `.shared-checkout.cache`, in the organization's data folder. It reads a session file again only when that file's date or size has changed.
- The cache holds session IDs, roles, checkout folders, file dates and file sizes. It holds no task or chat text. If it is missing, damaged or can't be written, the check reads the session files as before.
- Knowledge file headers with the same text are parsed once per session command. Each reader gets its own copy, and nothing is kept afterwards.
- The safety checks on team folders still run on every call.
- A role with limits may run the plugin's check command together with commands that only read, in one call. Anything else joined to it is still refused.

## Why

Every new chat read all sessions changed in the last 24 hours. In a busy project that is hundreds of megabytes. The same knowledge headers were also parsed many times.

| Message hook on Windows, a project with many sessions | Time |
|---|---|
| Before | about 9 s |
| After, first run without a cache | about 8 s |
| After, with the cache | about 5 s |

The first look through a project's untracked files can still be slow after a restart.

Codex often reads the check's instructions and runs the check in one call. Roles that may not edit refused that call, so the check could fail right after setup.

Checks on Linux: 582 affected tests passed and 3 were skipped. All 25 tests in the real Codex 0.180.0 passed. On Windows, the new tests for the faster start fail on the old code and pass on the new code. So do 10 of the 11 new test cases for the check. The other one protects something that already worked.

## Subsystem Impact

- **All chat apps and `session_hook`:** faster start, with the same output.
- **Records:** one new derived file per organization. It can be deleted at any time.
- **Codex plugin:** its setup does not have to be repeated. OpenCode and Grok Build get the same change for the check.
- **Dashboard and Studio:** not affected.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
