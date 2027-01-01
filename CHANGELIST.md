<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgPTaixGaQ7dSoLvkBSS8o1U)_

## Summary

Prepare the Default organization's main report in the background after each code update, so the next person to open it does not wait for the built-in checks to run again. GPT-6.3 Astra wrote the code, and Claude reviewed it.

Part of #212. It does not close it.

## Changes

- The dashboard server watches the files under `packages/*/src`. When they have been quiet for 10 seconds, it refreshes Default's main report once. Files that are only read do not count.
- That refresh and the one at server start run at low priority, with a limit of 5 minutes. When a page is waiting for one, it gets normal priority.
- `control_reuse` prints its process ID first. On Windows, the server otherwise knows only the small launcher that starts Python, and raising that one's priority changes nothing for the real work.
- The background refresh waits until no other export is running. If it fails, the current report stays, the server logs the usual warning, and the next request runs as before.
- The code hash that decides whether saved check results still apply now skips everything in `__pycache__`. Python's temporary bytecode files could change it during an export, and the results were then not saved.

## Why

Any change to the package code makes the saved results of the built-in checks out of date. On a busy PC, Default's first load then took 31 seconds. A repeat took 2.

## Subsystem Impact

The live dashboard server, and the command it uses to build Default's report. Page requests keep their normal priority and 60-second limit. Other organizations and the cost report are built as before. An update that is applied while the server runs needs no restart for this.

Limits: steady use of the dashboard can delay the background refresh, because it waits for other exports. A run that takes over a minute still saves the check results, but the next page builds its own report from them.

## Verification

- All 400 dashboard tests, the type check and the 14 tests of `control_reuse` pass on Linux. The new tests for the server and the process ID fail without the change.
- On Windows, in a copy without private records: a source edit started the refresh after 10.1 seconds, and it took 21.7 seconds at low priority. A page opened during it was answered in 0.01 seconds. The refresh did not start another one.
- On Windows, low priority reached the real Python process in 6 of 6 tries. With a page waiting, the launcher and the real process both went to normal priority.
- One existing test, `test_the_default_export_gives_the_same_evaluations_from_kept_results`, failed once on Windows and passed in the next 4 runs. The error was not kept. The temporary bytecode files are a possible cause, not a proven one. The Windows checks ran before that last fix.

**Not run:** the live dashboard with this change.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gegRpQ9ZshXQeDxkZxt
