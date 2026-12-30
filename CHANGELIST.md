## Summary

Studio can turn a course, manual or captioned lesson into an editable Guide. Authors select the sources, check the generated steps and publish to a team. An agent receives the action or reference most relevant to its task and can save progress for the next assignment.

## Changes

- [`dashboard/package.json:L8`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/package.json#L8) Runs the Guides suite as part of the standard dashboard tests.
- [`dashboard/scripts/guides.test.mjs:L1-L412`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/scripts/guides.test.mjs#L1-L412) Exercises draft editing, mixed imports and the Studio bridge, including the Python service when configured.
- [`dashboard/server/authoringPlugin.ts:L16-L594`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/server/authoringPlugin.ts#L16-L594) Routes team-scoped Guide requests to the Python service and cancels imports when the client disconnects.
- [`dashboard/src/components/GuideImport.tsx:L1-L205`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/src/components/GuideImport.tsx#L1-L205) Lets authors select course chapters, combine sources and attach stills before generating a draft.
- [`dashboard/src/components/Guides.tsx:L1-L511`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/src/components/Guides.tsx#L1-L511) Adds the team library, step editor, context preview and publication controls.
- [`dashboard/src/lib/guides.ts:L1-L381`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/src/lib/guides.ts#L1-L381) Encodes Studio requests and handles the draft and reference data shared by the editor and preview.
- [`dashboard/src/lib/workflowPause.ts:L4-L17`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/src/lib/workflowPause.ts#L4-L17) Explains why a run paused after using its Guide request budget.
- [`dashboard/src/pages/Studio.tsx:L35-L1278`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/dashboard/src/pages/Studio.tsx#L35-L1278) Makes Guides available from Studio with the current team selection.
- [`docs/guides.md:L1-L77`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/docs/guides.md#L1-L77) Walks authors and agents through import, publication, lookup, checkpoint recovery and access boundaries.
- [`packages/knowledge/src/knowledge/guide_import.py:L1-L662`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/knowledge/src/knowledge/guide_import.py#L1-L662) Turns headings, instructions, caption cues and linked media into ordered steps and traceable reference sections.
- [`packages/knowledge/src/knowledge/guides.py:L1-L98`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/knowledge/src/knowledge/guides.py#L1-L98) Validates Guide structure, references, links and size limits before publication.
- [`packages/knowledge/src/knowledge/mcp_server.py:L7-L130`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/knowledge/src/knowledge/mcp_server.py#L7-L130) Exposes Guide lookup and progress operations to an admitted agent and can return a referenced still.
- [`packages/knowledge/tests/test_guide_import.py:L1-L314`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/knowledge/tests/test_guide_import.py#L1-L314) Checks source order, cue continuity, procedural prose and safe source attribution.
- [`packages/knowledge/tests/test_guides.py:L1-L20`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/knowledge/tests/test_guides.py#L1-L20) Tests errors and boundary cases for authored and imported Guide documents.
- [`packages/knowledge/tests/test_mcp.py:L10-L28`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/knowledge/tests/test_mcp.py#L10-L28) Checks Guide access through the knowledge server.
- [`packages/pipeline/src/pipeline/authoring.py:L1264-L1440`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/authoring.py#L1264-L1440) Connects the Studio authoring service to the Guide library.
- [`packages/pipeline/src/pipeline/guide_cli.py:L1-L39`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/guide_cli.py#L1-L39) Allows a local agent to search, read and checkpoint using its current assignment.
- [`packages/pipeline/src/pipeline/guide_fetch.py:L1-L140`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/guide_fetch.py#L1-L140) Discovers chapter links and retrieves selected public HTTPS pages with destination, redirect and resource limits.
- [`packages/pipeline/src/pipeline/guide_images.py:L1-L65`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/guide_images.py#L1-L65) Validates uploaded stills and associates previews with the steps that reference them.
- [`packages/pipeline/src/pipeline/guide_library.py:L1-L1026`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/guide_library.py#L1-L1026) Stores team drafts and immutable revisions, ranks relevant excerpts and protects shared checkpoints against stale writes.
- [`packages/pipeline/src/pipeline/guide_session.py:L1-L141`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/guide_session.py#L1-L141) Scopes agent operations to the active session and assembles bounded context for admission and handoff.
- [`packages/pipeline/src/pipeline/role_injection_export.py:L22`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/role_injection_export.py#L22) Includes the Guide operation limit in the safe set of dashboard pause codes.
- [`packages/pipeline/src/pipeline/session_hook.py:L749-L2148`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/session_hook.py#L749-L2148) Supplies relevant Guide context when an assignment starts or changes.
- [`packages/pipeline/src/pipeline/studio_guides.py:L1-L189`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/studio_guides.py#L1-L189) Implements team-scoped import, validation, draft updates, publication and withdrawal.
- [`packages/pipeline/src/pipeline/workflow_controller.py:L498-L864`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/workflow_controller.py#L498-L864) Routes managed Guide requests and supplies relevant material during provider turns.
- [`packages/pipeline/src/pipeline/workflow_guard.py:L100-L129`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/workflow_guard.py#L100-L129) Allows the host to add scoped Guide suggestions when assembling a managed assignment.
- [`packages/pipeline/src/pipeline/workflow_guides.py:L1-L197`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/src/pipeline/workflow_guides.py#L1-L197) Enforces managed assignment boundaries, operation budgets and checkpoint continuity across steps.
- [`packages/pipeline/tests/test_guide_fetch.py:L1-L118`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/tests/test_guide_fetch.py#L1-L118) Checks chapter discovery, public destinations, redirect handling, credential checks and download limits.
- [`packages/pipeline/tests/test_guide_images.py:L1-L100`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/tests/test_guide_images.py#L1-L100) Exercises still validation, association and delivery within the image budget.
- [`packages/pipeline/tests/test_guide_library.py:L1-L288`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/tests/test_guide_library.py#L1-L288) Verifies team isolation, search, revision pinning, withdrawal and checkpoint conflicts.
- [`packages/pipeline/tests/test_guide_session.py:L1-L207`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/tests/test_guide_session.py#L1-L207) Checks relevant context, stale assignment rejection, handoff and rework.
- [`packages/pipeline/tests/test_guides_end_to_end.py:L1-L329`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/tests/test_guides_end_to_end.py#L1-L329) Compares task outcomes and context size for short and large manuals.
- [`packages/pipeline/tests/test_studio_guides.py:L1-L212`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/tests/test_studio_guides.py#L1-L212) Checks generation, review and publication through the Studio service.
- [`packages/pipeline/tests/test_workflow_guides.py:L1-L162`](https://github.com/Reality-Rode/core/blob/b94ef76264bf5d70ed236741b70eaff379a03186/packages/pipeline/tests/test_workflow_guides.py#L1-L162) Exercises managed lookup, progress, pause and handoff using a test provider.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/docs/guides-plan-9f32/CHANGELIST.md#L1) Records the feature scope, file changes and verification for reviewers.

## Why

A long manual can overwhelm the instructions an agent needs on every turn. A policy can stay short when the agent can look up a particular procedure, see its source and resume from the last verified step. A reviewable draft also gives the author a chance to correct missing checks and ambiguous instructions before agents see them.

## Subsystem Impact

- **Studio** accepts public HTTPS pages, selected chapters, pasted text, Markdown, HTML, VTT and SRT captions, and local stills. Authors can edit steps, link roles, policies or workflow steps, preview agent context and withdraw a publication. Import uses local parsing. Recordings need captions and the author supplies any stills.
- **Knowledge and storage** keep team publications, search and checkpoints in the organization's local Guide database. An open Guide stays on its revision through a handoff.
- **Session admission and managed workflows** prioritize an existing checkpoint, then task matches and explicit links. Agents can search or read more through the knowledge tool and CLI. An automatic excerpt is capped at 8 KiB of text, with at most 1 KiB of suggestions. Imported material carries no approval authority.
- **Privacy** keeps source text and uploaded stills out of saved role packs and dashboard exports. Relevant material can reach the assigned model provider. No training content, local library, credentials or team settings ship with this change.

## Verification

From the repository root in PowerShell with the project Python environment active and Node 24 on PATH, the following checks passed.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path (Get-Location) 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -q --tb=short packages/pipeline/tests/test_guide_images.py packages/knowledge/tests/test_guide_import.py packages/pipeline/tests/test_guide_session.py packages/pipeline/tests/test_workflow_guides.py packages/pipeline/tests/test_guides_end_to_end.py packages/pipeline/tests/test_guide_library.py packages/pipeline/tests/test_studio_guides.py packages/knowledge/tests/test_guides.py packages/knowledge/tests/test_mcp.py packages/pipeline/tests/test_guide_fetch.py -s
$env:RR_GUIDES_TEST_PYTHON = (Get-Command python).Source
Push-Location dashboard
npm test
npm run build
Pop-Location
git diff origin/main...HEAD --check
python -B scripts/publication_guard.py range (git rev-parse HEAD) (git rev-parse origin/main)
```

- 87 focused Python tests and 199 dashboard tests passed, including a Studio HTTP round trip. TypeScript and the production build passed. The managed workflow tests used a test provider. Both Git checks passed.
- The same checkpointed task with a 92-byte manual and a 1 MiB manual produced the same result and identical 1,867-byte startup payloads. Both runs fetched only the required reference.
- In a temporary Studio team, selected all 21 chapters of [Blender Studio's course](https://studio.blender.org/training/realistic-human-research/) and inspected the retopology step preview. The final service run generated 128 draft steps and 93 reference sections. After publication to a temporary library, a facial retopology task received 1,842 bytes of context from the right chapter. An unrelated invoice task received none.
