## Summary

Fixes two faults that came to light after [#198](https://github.com/Reality-Rode/core/pull/198). A session whose project folder was deleted is recorded again, and setting up a project's Python no longer needs Git on PATH.

## Changes

- `team_directories.py` treats a deleted folder as having no team, unless it was in an assigned folder. Until now the lookup failed, and the record was refused.
- `session_hook.py` goes on without a `--repo` folder only for a saved session that has no team. A new session, or one with a team, is refused with "The folder does not exist".
- `claude_hook.py` waits a day before it records a finished session whose folder is missing, because the folder can come back and its files can then be checked. After that, the record says that the project folder no longer exists. Codex and OpenCode use the same code.
- `knowledge/store.py` loads GitPython only to read a document's history. GitPython fails to load where Git is not on PATH.
- `ci.yml` also runs `test_claude_hook.py` in the Claude Code jobs, which include Windows.

## Why

- **Deleted folder:** after three refused attempts Reality Rode gives up on a session, and it removes the kept draft after 30 days. #198 caused this for deleted folders inside a Git checkout. On installations with assigned team folders it already happened before #198, for any deleted folder.
- **Git on PATH:** since #198, `session_hook` loads the knowledge package when it starts. The check of a new project's Python runs without PATH, so on Windows it failed and the project was not ready.

GitHub's checks missed both. The pipeline tests run only on Linux, where Python finds Git in `/usr/bin` even without PATH. The deleted-folder test ran outside any Git checkout and with no saved team folders, so it never reached the failing code.

## Subsystem Impact

Session records and new project setup.

- A deleted folder inside an assigned project is still refused, because its team can't be checked.
- A finished session whose folder was deleted is now recorded after a day, not at the next session start. `complete` still records it at once.
- A session that was already given up is not retried by itself. While its draft exists, `complete --session <id> --outcome unknown` records it.

## Verification

On Linux with Python 3.13:

- Both faults were reproduced before the fix, and the new tests cover them on Linux.
- Recovering a given-up session was tested on made-up records.
- `pytest` in `packages/pipeline`, installed as in GitHub's checks and run as an ordinary user: 4,005 passed and 62 skipped.
- An independent review found that the first version of this fix let new sessions start in the default organization when their worktree was missing, and that it skipped the Git check of a folder that was only moved for a while. Both are fixed and tested.

**Not run:** nothing was tried on a Windows PC.
