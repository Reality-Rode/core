## Summary

Work package CC-03 of the Claude Code compatibility plan. Claude Code can now find the RealityRode skill and the generated project instructions.

## Changes

- `packages/pipeline/src/pipeline/project_onboarding.py` reports when a Claude file hides `AGENTS.md` and can add or remove a managed `@AGENTS.md` import in an existing `CLAUDE.md`. It never creates that file.
- The same file replaces the `<provider>` placeholder with the provider name for each host. Installed blocks will show an available update.
- `dashboard/src/components/ProjectInstructions.tsx` shows the state and the matching action.
- `.claude/skills/realityrode-workflow/` is a copy of the skill for Claude Code. A test keeps both copies the same.
- `docs/ui-spec.md` describes the new behavior.

## Verification

- `tests/test_project_onboarding.py`, `tests/test_automatic_onboarding.py` and `tests/test_guided_setup.py` passed on Windows. In `dashboard`, the type check and `npm test` passed.
- Offline runs of the real Claude Code CLI showed the skill and the generated instructions reaching the model, with and without a `CLAUDE.md`.
