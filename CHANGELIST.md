## Summary

A team can start with just a name and ID. Leave every workflow unchecked to start empty, or select workflows to include their roles and policies immediately.

Closes #65

## Changes

- [`dashboard/src/components/TeamSetup.tsx:L51-L183`](https://github.com/Reality-Rode/core/blob/331ef5e3a932d1da19043ee20f31f18ed43d74a5/dashboard/src/components/TeamSetup.tsx#L51-L183) Mark workflows optional and allow submission even when the organization has none available.
- [`packages/pipeline/src/pipeline/team_setup.py:L152-L158`](https://github.com/Reality-Rode/core/blob/331ef5e3a932d1da19043ee20f31f18ed43d74a5/packages/pipeline/src/pipeline/team_setup.py#L152-L158) Accept empty lists while preserving ID validation and the existing check that roles match workflow participants.
- [`dashboard/src/components/TeamExplorer.tsx:L285-L293`](https://github.com/Reality-Rode/core/blob/331ef5e3a932d1da19043ee20f31f18ed43d74a5/dashboard/src/components/TeamExplorer.tsx#L285-L293) Show when a team has no workflows and offer Studio setup links only when that team can receive a workflow.
- [`dashboard/scripts/team-setup.test.mjs:L34-L51`](https://github.com/Reality-Rode/core/blob/331ef5e3a932d1da19043ee20f31f18ed43d74a5/dashboard/scripts/team-setup.test.mjs#L34-L51) Verify the creation request carries empty lists for both workflows and roles.
- [`dashboard/scripts/teamMap.test.mjs:L93-L100`](https://github.com/Reality-Rode/core/blob/331ef5e3a932d1da19043ee20f31f18ed43d74a5/dashboard/scripts/teamMap.test.mjs#L93-L100) Verify that selecting an empty team keeps other teams’ workflows and roles out of view.
- [`packages/pipeline/tests/test_team_setup.py:L180-L228`](https://github.com/Reality-Rode/core/blob/331ef5e3a932d1da19043ee20f31f18ed43d74a5/packages/pipeline/tests/test_team_setup.py#L180-L228) Check saved membership, exports, invalid requests, organization isolation and adding a first workflow later.

## Why

The dashboard and server required a workflow before a team could exist. This prevented creating teams in a new organization and forced users to select an unrelated workflow when they wanted to design their own.

## Subsystem Impact

Dashboard team setup and the pipeline’s team creation validation now support empty teams using the existing storage format. Studio can add the first workflow later and derive its roles. Existing team definitions, organization defaults and access controls are unchanged.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_team_setup.py packages/pipeline/tests/test_live_catalog.py packages/pipeline/tests/test_team_maps.py --tb=short` passed all 39 tests.
- In `dashboard/`, `node --experimental-strip-types --test scripts/team-setup.test.mjs scripts/teamMap.test.mjs` passed all 18 focused tests.
- In `dashboard/`, `npm test` passed all 174 tests and `npm run build` completed with Node 24. The Windows build used the optional Rolldown binding pinned in the lockfile.
- `git diff --check` passed.
