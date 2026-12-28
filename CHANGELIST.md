# Changelist

## Summary

Build the original Studio Dash room on Windows and verify 360 replay frames against an exact Git revision. The operator chooses a trusted local project. The organization’s dashboard rechecks the stored replay without launching Unity.

## Changes

- [`docs/plans/game-dev-studio.md:L43-L43`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/docs/plans/game-dev-studio.md#L43-L43) — Records the implemented Unity pilot acceptance result.
- [`docs/plans/game-dev-studio.md:L51-L51`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/docs/plans/game-dev-studio.md#L51-L51) — States what the scripted adapter evidence measures and what remains unmeasured.
- [`docs/plans/game-dev-studio.md:L65-L101`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/docs/plans/game-dev-studio.md#L65-L101) — Gives two-checkout PowerShell instructions, named organization setup, private output handling and pilot limits.
- [`docs/roadmap.md:L16-L17`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/docs/roadmap.md#L16-L17) — Updates priorities 4 and 5 with implemented CLI and Unity evidence.
- [`docs/roadmap.md:L72-L72`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/docs/roadmap.md#L72-L72) — Summarizes pilot progress and remaining evaluation work.
- [`examples/studio-dash/Assets/DashRoom.unity:L1-L51`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/DashRoom.unity#L1-L51) — Adds the Studio Dash sample scene.
- [`examples/studio-dash/Assets/DashRoom.unity.meta:L1-L7`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/DashRoom.unity.meta#L1-L7) — Adds stable Unity scene metadata.
- [`examples/studio-dash/Assets/DashSimulation.cs:L1-L109`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/DashSimulation.cs#L1-L109) — Implements deterministic dash, pause and cooldown simulation.
- [`examples/studio-dash/Assets/DashSimulation.cs.meta:L1-L2`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/DashSimulation.cs.meta#L1-L2) — Adds stable script metadata.
- [`examples/studio-dash/Assets/Editor.meta:L1-L8`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/Editor.meta#L1-L8) — Adds Unity Editor folder metadata.
- [`examples/studio-dash/Assets/Editor/StudioDashBuilder.cs:L1-L39`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/Editor/StudioDashBuilder.cs#L1-L39) — Adds the deterministic Win64 player build entry point.
- [`examples/studio-dash/Assets/Editor/StudioDashBuilder.cs.meta:L1-L2`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/Editor/StudioDashBuilder.cs.meta#L1-L2) — Adds stable builder metadata.
- [`examples/studio-dash/Assets/StudioDashInputRegression.cs:L1-L48`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/StudioDashInputRegression.cs#L1-L48) — Adds runtime input regression checks.
- [`examples/studio-dash/Assets/StudioDashInputRegression.cs.meta:L1-L2`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/StudioDashInputRegression.cs.meta#L1-L2) — Adds stable regression script metadata.
- [`examples/studio-dash/Assets/StudioDashReplay.cs:L1-L128`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/StudioDashReplay.cs#L1-L128) — Runs scripted player trials and writes frame evidence.
- [`examples/studio-dash/Assets/StudioDashReplay.cs.meta:L1-L2`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/StudioDashReplay.cs.meta#L1-L2) — Adds stable replay script metadata.
- [`examples/studio-dash/Assets/StudioDashRoom.cs:L1-L221`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/StudioDashRoom.cs#L1-L221) — Implements the playable room, movement and readiness cue.
- [`examples/studio-dash/Assets/StudioDashRoom.cs.meta:L1-L2`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Assets/StudioDashRoom.cs.meta#L1-L2) — Adds stable room script metadata.
- [`examples/studio-dash/Packages/manifest.json:L1-L6`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Packages/manifest.json#L1-L6) — Pins project package dependencies.
- [`examples/studio-dash/Packages/packages-lock.json:L1-L16`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/Packages/packages-lock.json#L1-L16) — Records resolved Unity package versions.
- [`examples/studio-dash/ProjectSettings/EditorBuildSettings.asset:L1-L11`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/ProjectSettings/EditorBuildSettings.asset#L1-L11) — Selects the pilot scene for builds.
- [`examples/studio-dash/ProjectSettings/ProjectSettings.asset:L1-L15`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/ProjectSettings/ProjectSettings.asset#L1-L15) — Configures the sample project and input behavior.
- [`examples/studio-dash/ProjectSettings/ProjectVersion.txt:L1-L1`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/examples/studio-dash/ProjectSettings/ProjectVersion.txt#L1-L1) — Pins Unity Editor 6000.4.11f1.
- [`packages/pipeline/src/pipeline/export_ui.py:L219-L222`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/packages/pipeline/src/pipeline/export_ui.py#L219-L222) — Exports the selected organization's verified replay evaluation.
- [`packages/pipeline/src/pipeline/studio_playtest.py:L1-L298`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/packages/pipeline/src/pipeline/studio_playtest.py#L1-L298) — Verifies the selected organization’s replay and permits a fresh supervised attempt after a damaged local record.
- [`packages/pipeline/tests/test_studio_playtest_export.py:L1-L305`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/packages/pipeline/tests/test_studio_playtest_export.py#L1-L305) — Tests export scope, stale evidence and recovery while protecting conflicting ownership claims.
- [`packages/runtime/src/realityrode_runtime/studio_playtest.py:L1-L359`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/packages/runtime/src/realityrode_runtime/studio_playtest.py#L1-L359) — Builds the pinned Unity project and verifies the Win64 replay.
- [`packages/runtime/tests/test_studio_playtest.py:L1-L307`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/packages/runtime/tests/test_studio_playtest.py#L1-L307) — Covers replay integrity, clean checkout requirements and runner failures.
- [`CHANGELIST.md:L1-L42`](https://github.com/Reality-Rode/core/blob/feat/studio-playtest/CHANGELIST.md#L1-L42) — Provides the pull request description and per-file change links.

## Why

The pilot now has reproducible scripted Unity evidence tied to a clean source revision. Two checkouts keep the operator harness separate from the trusted game project, while named organization evidence stays local to the harness.

## Subsystem Impact

Unity sample project, runtime playtest runner, pipeline organization export and Game Dev Studio operator documentation.

## Verification

- Unity Editor 6000.4.11f1 Win64 build and four scripted trials passed across gap and wall lanes at 30 and 60 fps, producing 360 verified frames.
- `python -B -m pytest -q packages/pipeline/tests/test_studio_playtest_export.py` — 25 passed.
- `python -B -m pytest -q packages/runtime/tests` — 56 passed.
- No blind acceptance, representative performance proof, visual proof or 36-run paired pilot is claimed.
