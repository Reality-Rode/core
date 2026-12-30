## Summary

Refs #93. Rehearse Studio Dash on Win64 with a working cue and a deliberately inverted cue. Keep the comparison closed until representative hardware, human play, independent holdout validation, remaining controls and an approved study freeze are in place.

## Changes

- [`examples/studio-dash/Assets/StudioDashReplay.cs:L2-L226`](https://github.com/Reality-Rode/core/blob/test/unity-readiness-93-h6/examples/studio-dash/Assets/StudioDashReplay.cs#L2-L226) uses the same input script in the headless proof and the timed graphical run. It records frame intervals and captures two cue states outside the timed windows.
- [`examples/studio-dash/Assets/StudioDashRoom.cs:L22-L177`](https://github.com/Reality-Rode/core/blob/test/unity-readiness-93-h6/examples/studio-dash/Assets/StudioDashRoom.cs#L22-L177) draws the scripted room state and limits intentional cue inversion to the rehearsal.
- [`packages/runtime/src/realityrode_runtime/studio_playtest.py:L36-L322`](https://github.com/Reality-Rode/core/blob/test/unity-readiness-93-h6/packages/runtime/src/realityrode_runtime/studio_playtest.py#L36-L322) checks both live controls, preserves the private timing and hardware record, and randomizes the sides of the four-image packet.
- [`packages/runtime/tests/test_studio_playtest.py:L310-L430`](https://github.com/Reality-Rode/core/blob/test/unity-readiness-93-h6/packages/runtime/tests/test_studio_playtest.py#L310-L430) covers stale runs, missing frames, incorrect cues, swapped timing rows, incomplete timing, tampered players and unsuitable captures.
- [`docs/plans/game-dev-studio.md:L150-L174`](https://github.com/Reality-Rode/core/blob/test/unity-readiness-93-h6/docs/plans/game-dev-studio.md#L150-L174) explains the supervised run, masked review and outstanding prerequisites.
- [`docs/roadmap.md:L53-L95`](https://github.com/Reality-Rode/core/blob/test/unity-readiness-93-h6/docs/roadmap.md#L53-L95) records milestone 5 evidence and the work remaining before the comparison.
- [`CHANGELIST.md:L1-L28`](https://github.com/Reality-Rode/core/blob/test/unity-readiness-93-h6/CHANGELIST.md#L1-L28) records this PR and its verification.

## Why

The headless replay verifies game logic. Its simulated rates cannot show frame pacing or whether a reviewer can spot a broken visual cue.

## Subsystem Impact

The supervised runtime can now launch two graphical controls after a successful headless run. The default player, replay schema and dashboard evidence stay unchanged. Hardware, timing, images and the answer key stay in private operator storage.

## Verification

- With local package sources, `python -B -m pytest -q packages/runtime/tests packages/pipeline/tests/test_studio_playtest_export.py --tb=short` passed 99 tests.
- From clean revisions `4a45e8b`, `be06ee6` and `d4879a4`, `python -B -c "import sys; from pathlib import Path; from realityrode_runtime.studio_playtest import run_unity; r=run_unity(Path.cwd(),sys.argv[1],Path(sys.argv[2]),Path(sys.argv[3]),rehearse=True); print(r['revision'], len(r['report']['trials']))" (git rev-parse HEAD) $editor $run` passed with Unity 6000.4.11f1 and a new private output path each time. Each pass covered gap and wall at 30 and 60 fps across 360 frames. The verifier rejected the inverted cue, a stale report, a missing gap frame and an incorrect wall position.
- After review, `d4879a4` bound timing to lane and rate and rejected swapped rows in both live reports. Four masked captures matched across builds. An independent AI reviewer identified both controls and corrected one transcription on reinspection. The repeat showed variable pacing under load. Human play and representative performance remain unverified.
- `git diff --check origin/main` passed.
