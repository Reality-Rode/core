## Summary

Explain what a pending request allows. Accept a readable reply or a verified selection from a host with synchronous approval questions. Keep unverified button payloads blocked.

Refs #282. Draft pending independent review and required checks.

## Changes

- [`packages/pipeline/src/pipeline/codex_hook.py:L16-L501`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/packages/pipeline/src/pipeline/codex_hook.py#L16-L501) Bind approval to the displayed request and validate user replies before retry.
- [`packages/pipeline/tests/test_codex_hook.py:L7-L742`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/packages/pipeline/tests/test_codex_hook.py#L7-L742) Exercise scoped approvals, replay protection and denial.
- [`packages/pipeline/tests/test_needless_codes.py:L27-L451`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/packages/pipeline/tests/test_needless_codes.py#L27-L451) Check that routine reads still avoid approval requests.
- [`packages/pipeline/tests/codex_cli/test_codex_plugin_cli.py:L317-L320`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/packages/pipeline/tests/codex_cli/test_codex_plugin_cli.py#L317-L320) Exercise the approval flow in the offline Codex CLI fixture.
- [`docs/codex.md:L50`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/docs/codex.md#L50) Point users to readable approval guidance.
- [`docs/codex-approvals.md:L1-L25`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/docs/codex-approvals.md#L1-L25) Explain available prompts, response formats and permission scope.
- [`docs/roadmap.md:L58`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/docs/roadmap.md#L58) Track approval verification under the approvals milestone.
- [`packages/pipeline/tests/test_game_studio_org.py:L220-L236`](https://github.com/Reality-Rode/core/blob/fix/codex-readable-approvals/packages/pipeline/tests/test_game_studio_org.py#L220-L236) Exercise readable folder-approval replies on a Studio ticket and keep a mismatched session blocked.

## Why

An opaque code gave little indication of the permission being granted. Selecting a response in a client that did not forward it as a user prompt left the request blocked.

## Subsystem Impact

Codex checks the pending action against the current chat, actor and assignment. Untrusted message content cannot stand in for an authenticated button response.

## Verification

- With package sources on `PYTHONPATH`, `python -B -m pytest -q packages/pipeline/tests/test_codex_hook.py -k "approval or user_can_allow_one_command"` passed all 8 selected checks.
- With `RR_CODEX_CLI` set to the pinned 0.180.0 executable, `python -B -m pytest -q packages/pipeline/tests/codex_cli/test_codex_plugin_cli.py -k test_a_reviewers_edits_are_stopped_until_the_user_allows_one` passed. Only the approved command wrote to the temporary project on resume.
- Disposable Codex app-server sessions on 0.179.0 and 0.180.0 exercised an explicit synchronous approval and the exact retry. The changed command remained blocked. Synchronous choices require host support. Standard chats use the typed reply. Asynchronous button responses and annotated text do not convey permission.
- The disclosure follow-up passed 12 focused cases on rerun. `python -B -m pytest -q packages/pipeline/tests/test_codex_hook.py -k "approval or user_can_allow_one_command"` includes redacted handoff outcomes, provider exceptions and workflow-start details.
- `python -B -m pytest -q packages/pipeline/tests/test_game_studio_org.py packages/pipeline/tests/test_codex_hook.py -k "codex_ticket or approval or user_can_allow_one_command"` passed all 13 selected cases.
- `git diff --check` passed.
