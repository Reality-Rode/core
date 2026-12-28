## Summary

Generate new Codex workflow proposals from structured steps and communication permissions. Studio writes the workflow metadata locally, validates the candidate and keeps the prompt available when a draft fails.

## Changes

- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/fix/codex-workflow-drafts/CHANGELIST.md#L1) — Record the fix and verification for review.
- [`dashboard/scripts/workflow-smoke.mjs:L82-L452`](https://github.com/Reality-Rode/core/blob/fix/codex-workflow-drafts/dashboard/scripts/workflow-smoke.mjs#L82-L452) — Exercise a rejected workflow followed by a successful draft, approval and start with an offline provider.
- [`dashboard/src/components/CodexSetup.tsx:L85-L90`](https://github.com/Reality-Rode/core/blob/fix/codex-workflow-drafts/dashboard/src/components/CodexSetup.tsx#L85-L90) — Explain provider state and unrecognized results without exposing raw protocol errors.
- [`dashboard/src/pages/Studio.tsx:L611-L627`](https://github.com/Reality-Rode/core/blob/fix/codex-workflow-drafts/dashboard/src/pages/Studio.tsx#L611-L627) — Preserve the draft form, distinguish connection failures from validation errors and refresh stale provider status.
- [`packages/pipeline/src/pipeline/drafter.py:L30-L775`](https://github.com/Reality-Rode/core/blob/fix/codex-workflow-drafts/packages/pipeline/src/pipeline/drafter.py#L30-L775) — Use structured output for new Codex workflows and keep validation failures separate from authentication.
- [`packages/pipeline/src/pipeline/workflow_proposal.py:L1-L122`](https://github.com/Reality-Rode/core/blob/fix/codex-workflow-drafts/packages/pipeline/src/pipeline/workflow_proposal.py#L1-L122) — Build the workflow from constrained suggestions and validate roles, policies and directed communication against current organization definitions.
- [`packages/pipeline/tests/test_workflow_proposal.py:L1-L165`](https://github.com/Reality-Rode/core/blob/fix/codex-workflow-drafts/packages/pipeline/tests/test_workflow_proposal.py#L1-L165) — Verify game studio collaboration, one-way channels, redaction, reference checks, safe retries and editor compatibility.

## Why

A successful provider probe could be followed by a generic result refusal. The old draft request asked for a Markdown string and left Codex to infer the entire managed workflow schema. Invalid workflow content could also clear a healthy provider probe.

## Subsystem Impact

The local Codex App Server continues to use ChatGPT sign-in. Generation receives the owner's request and the organization's currently eligible role and policy IDs. The host retains control of document identity, file permissions, checks, limits and completion hooks. Existing refinements and non-workflow drafts keep their current contracts. A failed suggestion cannot stage a proposal or silently retry a model request.

## Verification

- `python -B -m pytest -q packages/pipeline/tests/test_workflow_proposal.py packages/pipeline/tests/test_workflow_provider_api.py packages/pipeline/tests/test_workflow_draft.py packages/pipeline/tests/test_drafter.py packages/pipeline/tests/test_codex_provider.py packages/pipeline/tests/test_authoring.py --tb=short` passed 108 tests.
- In `dashboard`, `npm test` passed 72 tests and `npm run build` passed with the existing bundle-size warning.
- In `dashboard`, `node scripts/workflow-smoke.mjs --browser` passed the Chromium and HTTP checks using an offline provider. No live model request was made.
- `git diff --check` passed.
