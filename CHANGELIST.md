<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Starting a chat in a project with many saved sessions now takes about half as long. In Benjamin's RTS Studio project, RealityRode's part fell from about 9.4 seconds to between 4.3 and 5.2. GPT-6.3 Astra wrote the code, and Claude reviewed it.

## Changes

- The check for other sessions in the same checkout keeps a small cache, `.shared-checkout.cache`, in the organization's data folder. It reads a session file again only when that file's date or size has changed.
- The cache holds session IDs, roles, checkout folders, file dates and file sizes. It holds no task or chat text. If it is missing, damaged or can't be written, the check reads the session files as before.
- Knowledge file headers with the same text are parsed once per run. Each reader gets its own copy.
- The safety checks on team folders still run on every call.

## Why

Every new chat read all sessions changed in the last 24 hours. In RTS Studio these were up to 348 files and 644 MB. The same knowledge headers were also parsed many times.

| Message hook on Benjamin's PC, same copy of the records | Time |
|---|---|
| Before | 15.7, 9.6 and 9.2 s |
| After, first run without a cache | 7.6 s |
| After, with the cache | 5.2 and 4.3 s |

The first run before the change was probably slower because Windows had not read the files yet. The first look through a project's untracked files can still be slow after a restart.

Checks on Linux: 395 affected tests passed and 2 were skipped. All 25 tests in the real Codex 0.180.0 passed. On Windows, the four new tests fail on the old code and pass on the new code.

## Subsystem Impact

- **All chat apps and `session_hook`:** faster start, with the same output.
- **Records:** one new derived file per organization. It can be deleted at any time.
- **Codex plugin:** its setup does not have to be repeated.
- **Dashboard and Studio:** not affected.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
