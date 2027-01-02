## Summary

Release RealityRode 0.3.1. Integrate [#279](https://github.com/Reality-Rode/core/pull/279), [#283](https://github.com/Reality-Rode/core/pull/283), [#284](https://github.com/Reality-Rode/core/pull/284), [#285](https://github.com/Reality-Rode/core/pull/285) and [#286](https://github.com/Reality-Rode/core/pull/286). Closes #280. Closes #281. Closes #282. Refs #162.

## Changes

- [Team repositories](https://github.com/Reality-Rode/core/blob/release/0.3.1/docs/team-repositories.md) let teams share an organization without sharing a Git checkout. Existing assignments keep the default repository.
- [Local workflows](https://github.com/Reality-Rode/core/blob/release/0.3.1/docs/local-workflows.md) start at the first step with the selected feature. A switch to another Studio workflow now returns a refusal instead of reporting a misleading success. Studio shows local plan steps separately from managed operations.
- [Codex approvals](https://github.com/Reality-Rode/core/blob/release/0.3.1/docs/codex-approvals.md) identify the action and accept a readable reply. A trusted synchronous chooser can offer buttons. Earlier pending codes and broad grants need a new request.
- [Provider coverage](https://github.com/Reality-Rode/core/blob/release/0.3.1/docs/provider-parity.md) records the four adapters tested, historical CLI versions and remaining gaps.
- Update the workspace, six Python packages and three plugin versions to 0.3.1.

## Why

A team could select a workflow but check changes against another team's repository. Studio could also report a successful workflow change while keeping the previous assignment. A local plan could be blocked by a managed workflow check. The release fixes these cases and explains what each Codex approval permits.

## Subsystem Impact

The team directory registry is local. Existing organizations keep their configured Git target. Managed operations still require authorization. Codex users should [repeat setup and trust the updated hooks](https://github.com/Reality-Rode/core/blob/release/0.3.1/docs/codex.md#update).

## Verification

- The four in-process adapters reproduced the false success on `06235f5`. Combining `09a76bf` and `fdfbd81` passed 12 adapter cases and 17 tests in `test_codex_local_workflow.py`, `test_team_repositories.py` and `test_team_directories.py`.
- Run the dashboard suite and build, the separate team repository test, Python package tests, publication checks and the four provider jobs on the integrated revision. Verify the release tag and version declarations match before announcing the update.
