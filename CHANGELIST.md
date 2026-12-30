## Summary

An assigned write folder now covers its contents with or without a final `/`. Studio sessions that have no write folders are told so at admission, handoff and rework.

Closes #142 and closes #143.

## Changes

- [`packages/pipeline/src/pipeline/git_enforcement.py:L557`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/git_enforcement.py#L557) makes a plain assigned path cover itself and anything inside it. The Git check and the Claude Code edit check both use this function. Patterns with `*`, `?` or `[` match as before.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L624`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/git_enforcement.py#L624) applies the same rule to documentation assignments. An assigned `.md` or `.txt` file still covers only that file.
- [`packages/pipeline/src/pipeline/edit_scope.py:L46`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/edit_scope.py#L46) recognizes a documentation folder written without `/`. Protected folders, links and other file types are still refused.
- [`packages/pipeline/src/pipeline/session_hook.py:L551`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/session_hook.py#L551) uses that for the documentation permission, and [`packages/pipeline/src/pipeline/session_hook.py:L3099`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/session_hook.py#L3099) accepts the same form for specialist tickets.
- [`packages/pipeline/src/pipeline/session_hook.py:L728`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/session_hook.py#L728) adds the read-only notice. A role that may edit gets a warning and a way to continue. Other roles get a plain note, which also appears when the assigned paths don't qualify for a documentation assignment.
- [`packages/pipeline/src/pipeline/claude_hook.py:L292`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/claude_hook.py#L292) repeats the notice in the Claude Code session notes. [`packages/pipeline/src/pipeline/claude_hook.py:L398`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/src/pipeline/claude_hook.py#L398) drops the advice to add a final `/`.
- [`docs/plans/game-dev-studio.md:L200`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/docs/plans/game-dev-studio.md#L200) and [`docs/ui-spec.md:L116`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/docs/ui-spec.md#L116) describe both rules.
- Tests: [`packages/pipeline/tests/test_git_enforcement.py:L166`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/tests/test_git_enforcement.py#L166), [`packages/pipeline/tests/test_claude_hook.py:L760`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/tests/test_claude_hook.py#L760), [`packages/pipeline/tests/test_studio_docs.py:L131`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/tests/test_studio_docs.py#L131), [`packages/pipeline/tests/test_studio_handoff.py:L347`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/tests/test_studio_handoff.py#L347) and [`packages/pipeline/tests/test_team_admission.py:L373`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/tests/test_team_admission.py#L373).
- [`packages/pipeline/tests/test_edit_scope.py:L145`](https://github.com/Reality-Rode/core/blob/fix/assigned-folder-scope/packages/pipeline/tests/test_edit_scope.py#L145) expected `docs/plans` without `/` to be refused. It now expects it to be accepted, as #142 asks, and still refuses `docs/plan`.

## Why

A session assigned `src/game` failed the check for `src/game/a.py`, while `src/game/` passed. With the Claude Code plugin, the valid edit was refused before it ran. A Studio step without write folders found out only when it recorded its work.

A handoff still clears the assigned paths, so no step inherits write access. Outside Studio, an empty list doesn't mean read-only, so there is no notice there.

**Known limits**

- A path is compared by name only. If an assigned file is replaced by a folder with the same name, the assignment covers that folder. For documentation assignments the Git check refuses this when the session records.
- A folder name that contains `[` still needs a final `/`. Documentation assignments and tickets don't support such names.
- A new documentation folder with a dot in its name needs a final `/`, and the reply says so.
- Studio still refuses a different spelling of the same path when it is repeated within a step, for example `src/game/` after `src/game`.
- Managed workflows have their own path check, which still needs the `/`.

## Subsystem Impact

Session admission, handoff and rework, the Git check, and the Claude Code edit check.

## Verification

- The pipeline test suite ran in 20 parallel parts on Windows, with `pytest -q --tb=short`: 2,403 passed, 1 skipped, 1 failed. The failure was the old expectation in `test_edit_scope.py` described above. After updating it, that file passes. The tests that need the real Claude Code CLI (`tests/claude_code`) were not run locally.
- The new tests cover both spellings, existing and new folders, and sibling names such as `src/game2`. They go through admission, handoff, rework, tickets, the documentation permission and the Claude Code edit check, using disposable repositories.
- An independent code and security review found no access outside the assigned name. Its two medium findings were fixed: a silent reply for some documentation folders, and recovery steps in the warning that did not work.
- Linux is covered by this pull request's checks.
