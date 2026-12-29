## Summary

Choose Claude in the model picker and select **Ask Claude**. Studio prepares a prompt to copy into an existing chat. Paste the whole reply back into Studio to review it. The wizard keeps the current project and team in place until the user accepts a change.

## Changes

- [`dashboard/scripts/claude-handoff.test.mjs:L3-L124`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/scripts/claude-handoff.test.mjs#L3-L124) Exercise plain and formatted replies, interrupted renewals, invalid pastes, model selection and source labels.
- [`dashboard/src/components/AIConnections.tsx:L6-L236`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/components/AIConnections.tsx#L6-L236) Show how to use an existing Claude chat and set a preferred model without installing a client.
- [`dashboard/src/components/ClaudeHandoff.tsx:L3-L218`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/components/ClaudeHandoff.tsx#L3-L218) Guide users through copying the prompt, sending it in Claude and bringing the answer back. Keep the reply editable when a check fails.
- [`dashboard/src/components/ModelPicker.tsx:L2-L51`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/components/ModelPicker.tsx#L2-L51) Use familiar Claude model names and explain the copy and paste step in the picker.
- [`dashboard/src/components/ProjectWizard.tsx:L94-L310`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/components/ProjectWizard.tsx#L94-L310) Show what the prompt includes and make Ask Claude the next action for a Claude selection.
- [`dashboard/src/components/ShadowInterview.tsx:L269-L322`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/components/ShadowInterview.tsx#L269-L322) Explain how to get interview scenarios from a Claude chat before sharing a draft.
- [`dashboard/src/lib/claudeHandoff.ts:L3-L87`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/lib/claudeHandoff.ts#L3-L87) Read a single answer from a pasted reply, renew matching expired requests and release requests even when cancellation coincides with renewal.
- [`dashboard/src/lib/modelSelection.ts:L3-L100`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/lib/modelSelection.ts#L3-L100) Label pasted answers as unverified and give plain-language guidance for invalid replies and cancellations.
- [`dashboard/src/pages/Studio.tsx:L1116-L1718`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/dashboard/src/pages/Studio.tsx#L1116-L1718) Apply the same Ask Claude action and sharing guidance to drafting and refinement.
- [`docs/studio-connections.md:L13-L50`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/docs/studio-connections.md#L13-L50) Document the steps to try Claude, check private details and recover from incomplete answers.
- [`packages/pipeline/src/pipeline/drafter.py:L11-L979`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/packages/pipeline/src/pipeline/drafter.py#L11-L979) Bind the reply to its original inputs, derive identifiers from masked briefs and keep the existing draft checks.
- [`packages/pipeline/src/pipeline/studio_connections.py:L197-L198`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/packages/pipeline/src/pipeline/studio_connections.py#L197-L198) Clarify why the catalogue can offer Claude models without asserting an active sign-in.
- [`packages/pipeline/src/pipeline/studio_providers/claude_code.py:L1-L288`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/packages/pipeline/src/pipeline/studio_providers/claude_code.py#L1-L288) Replace the terminal and local listener with short-lived in-memory requests, task-specific prompts, credential masking and strict reply checks.
- [`packages/pipeline/tests/test_studio_claude.py:L1-L326`](https://github.com/Reality-Rode/core/blob/c1c64d623662275050c8e45a70bc2669b0e38292/packages/pipeline/tests/test_studio_claude.py#L1-L326) Cover example replies, credential masking, cancellation, isolation and the absence of extra files, processes and network listeners.
- [`CHANGELIST.md:L1`](https://github.com/Reality-Rode/core/blob/feat/claude-guided-prompts/CHANGELIST.md#L1) Record the scope and verification steps for this change.

## Why

The old Claude flow asked people to install a command-line client, run a command and approve tools. A person who already uses Claude can now finish the same task with familiar copy and paste actions. The preview shows exactly what they can share, and a prepared follow-up message helps fix an incomplete answer.

## Subsystem Impact

- The project wizard, Studio drafting and refinement, and Shadowing share the same dialog. Settings explains the steps and lets people choose a preferred model. Codex and Gemini keep their existing connection paths.
- The local worker masks recognizable credentials, checks pasted content against the original request and runs the existing validators before review. The project prompt excludes the folder path and files. Users should still check for private information in the preview.
- Studio keeps the existing provider identifier for saved preferences. It records pasted replies as unverified because it cannot see which model was used in Claude. This flow adds no account credentials, background listener or runtime dependency.

## Verification

- In `dashboard` with Node 24, `npm test` passed all 153 tests and `npm run build` succeeded.
- In `packages/pipeline`, `python -B -m pytest -q -p no:cacheprovider --tb=short tests/test_studio_claude.py tests/test_studio_connections.py tests/test_drafter.py tests/test_wizard_plan.py tests/test_shadow_interview.py tests/test_workflow_provider_api.py` passed 131 tests after the fixes.
- Ran `python -B -m pytest -q -p no:cacheprovider --tb=line` with the remaining 123 pipeline test files in four disjoint groups. 1,530 passed and one was skipped.
- The initial combined Python run hit duplicate `test_store` module names. Ran `python -B -m pytest -q -p no:cacheprovider --tb=line` from each remaining package as in CI. Runtime passed 56 tests, closedloop 7, harness 93, knowledge 21 and metrics 16.
- At the repository root, `python -B -m pipeline.ci_gate` passed the policy cases and injection benchmark. `git diff --cached --check` and `python -B scripts/publication_guard.py staged` passed.
- The independent reviewer checked quoted YAML IDs and one-way feedback channels. Security review checked credential masking and cancellation during a renewal. All reported findings passed re-verification.
- Used an isolated browser wizard with a synthetic project, simulated provider connections and the real Python reply validator. An incomplete reply stayed editable. A corrected reply in a code block opened team review. Cancelling another attempt preserved the reviewed team. No live Claude prompts were sent.

### Try the wizard

1. Describe a project and choose a folder. Select **Claude Sonnet** and then **Ask Claude**.
2. Choose **Preview prompt**, check what will be shared, and select **Copy prompt**.
3. Select **Open Claude** or use an existing Claude app. Send the prompt in a new chat and copy the full answer.
4. Paste the answer into the wizard and choose **Review team**. Check the roles, workflow and policies. Creating the project is a separate choice.
