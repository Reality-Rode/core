## Summary

Game Dev Studio owners can let selected read roles create and edit ordinary Markdown and text files in the target repository’s docs/ folder. The permission is off by default and each team can select its own roles.

## Changes

- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/CHANGELIST.md#L1) — Describe the scope and test results for review.
- [`docs/plans/game-dev-studio.md:L157-L193`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/docs/plans/game-dev-studio.md#L157-L193) — Explain how to opt in a local team, narrow assignments and interpret Git checks.
- [`docs/plans/path-aware-edits.md:L3-L5`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/docs/plans/path-aware-edits.md#L3-L5) — Separate the shipped Studio check from the broader proposal for agent tooling.
- [`packages/pipeline/src/pipeline/edit_scope.py:L1-L85`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/packages/pipeline/src/pipeline/edit_scope.py#L1-L85) — Recognize ordinary project documents and reject instruction files, unsafe paths, links and executable files.
- [`packages/pipeline/src/pipeline/git_enforcement.py:L225-L525`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/packages/pipeline/src/pipeline/git_enforcement.py#L225-L525) — Check baseline, index and working-tree evidence for the complete set of observed changes.
- [`packages/pipeline/src/pipeline/session_hook.py:L480-L2435`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/packages/pipeline/src/pipeline/session_hook.py#L480-L2435) — Apply an owner’s role list to new Studio steps and enforce revocation without relaxing the code prohibition.
- [`packages/pipeline/tests/test_edit_scope.py:L1-L253`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/packages/pipeline/tests/test_edit_scope.py#L1-L253) — Exercise Git modes, staging, aliases, assignment boundaries and mixed edits.
- [`packages/pipeline/tests/test_studio_docs.py:L1-L127`](https://github.com/Reality-Rode/core/blob/fix/studio-docs-scope/packages/pipeline/tests/test_studio_docs.py#L1-L127) — Verify five read roles, team isolation, narrow assignments and Studio handoffs with real Git checkouts.

## Why

Studio classified every observed file change as a code edit. A designer could describe a brief in chat but failed the Git check when saving that same brief to an assigned document.

## Subsystem Impact

The supervised Game Delivery CLI reads the owner’s docs_editors mapping from the local workflow. A new step requires a matching directory team at the project root and an existing prohibition on code edits. A narrower assignment stays in force. An explicitly empty assignment stays read-only. Changes to source, instructions, protected directories, links, tracked deletions and HEAD fail the check. The check uses Git evidence at record and handoff time. Ignored untracked files and edits restored before inspection are outside its coverage.

No templates, organization settings, project files, model choices or active managed runs are included. Managed provider sessions retain their existing isolation.

## Verification

- `python -B -m pytest -q -p no:cacheprovider --tb=short packages/pipeline/tests/test_studio_docs.py packages/pipeline/tests/test_edit_scope.py packages/pipeline/tests/test_git_enforcement.py packages/pipeline/tests/test_studio_handoff.py packages/pipeline/tests/test_team_admission.py packages/pipeline/tests/test_session_hook.py packages/pipeline/tests/test_alignment.py` passed 156 tests on Windows with one POSIX mode check skipped.
- `python -B -m pytest -q -p no:cacheprovider --tb=short packages/pipeline/tests` reached 59% without failures before draft submission. The test-pipeline CI check runs the full suite on Linux. The focused run covers changes made after the full suite started.
- `python -B -m pipeline.injection_benchmark --split dev --json` passed the development gate with no Tier 1 failures.
- `git diff --check` passed. Both code review and security review approved the corrected path checks.
