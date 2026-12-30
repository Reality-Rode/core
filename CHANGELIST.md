## Summary

Closes #87. Keep organization directories separate and verify that withdrawing a staged grant stops the next read without interrupting another organization.

## Changes

- [`packages/pipeline/src/pipeline/org_resolver.py:L80-L116`](https://github.com/Reality-Rode/core/blob/fix/p0-isolation-30f2/packages/pipeline/src/pipeline/org_resolver.py#L80-L116) Reject a redirected organization directory and default paths that overlap the named organizations.
- [`packages/pipeline/tests/test_org_isolation.py:L1-L38`](https://github.com/Reality-Rode/core/blob/fix/p0-isolation-30f2/packages/pipeline/tests/test_org_isolation.py#L1-L38) Reproduce the overlap with temporary directory links on Unix and junctions on Windows.
- [`packages/pipeline/tests/test_dispatch_boundaries.py:L82-L236`](https://github.com/Reality-Rode/core/blob/fix/p0-isolation-30f2/packages/pipeline/tests/test_dispatch_boundaries.py#L82-L236) Check both private responses and local trace files after interleaved dispatches and retries. Block reads after grant withdrawal and retry the unaffected job.
- [`docs/managed-project-reads.md:L85-L96`](https://github.com/Reality-Rode/core/blob/fix/p0-isolation-30f2/docs/managed-project-reads.md#L85-L96) Describe verification and the operator’s responsibilities.
- [`docs/roadmap.md:L12`](https://github.com/Reality-Rode/core/blob/fix/p0-isolation-30f2/docs/roadmap.md#L12) Record the supervised result and the remaining check before unattended use.
- [`CHANGELIST.md:L1-L36`](https://github.com/Reality-Rode/core/blob/fix/p0-isolation-30f2/CHANGELIST.md#L1-L36) Record this PR’s scope and verification.

## Why

The default organization shares its root with the checkout. A link into a named organization could pass the existing root check and select its private files. The new checks reject that overlap before callers receive paths.

## Subsystem Impact

Organization resolution now rejects overlapping layouts. Dispatch, retry and tracing behavior stays unchanged. These tests use temporary projects, private mock responses and a local trace processor. A trusted operator must still protect the files and confirm non-delivery before retrying. Revocation cannot recall material already sent.

## Verification

| Synthetic check | Original | Changed |
| --- | --- | --- |
| Five default directories and one redirected organization directory | Six overlaps accepted | Six refused |
| Same paths and run IDs, distinct instructions and inputs, reverse-order retries | Passed | Passed with separate trace destinations and stable operation IDs |
| Foreign provider and foreign retry ID | Refused | Refused |
| Grant removed after claim, before retry or after retry claim | Passed | No snapshot read or stale response. Peer retry succeeded. |

Run from the repository root with the corresponding package sources on PYTHONPATH.

- `python -B -m pytest -q packages/pipeline/tests/test_org_isolation.py packages/pipeline/tests/test_dispatch_boundaries.py -k "directory_cannot_alias or namespace_cannot_be_redirected or interleaved_private or withdrawal_blocks" --tb=line` gave six failures and four passes with the original sources and ten passes with this branch.
- `python -B -m pytest -q packages/pipeline/tests/test_org_resolver.py packages/pipeline/tests/test_org_runtime.py packages/pipeline/tests/test_org_workflow_integration.py packages/pipeline/tests/test_workflow_inputs.py packages/pipeline/tests/test_workflow_access.py packages/pipeline/tests/test_workflow_controller.py packages/pipeline/tests/test_dispatch_boundaries.py packages/pipeline/tests/test_folder_access.py packages/pipeline/tests/test_workflow_references.py packages/pipeline/tests/test_studio_documents.py packages/runtime/tests/test_trace_isolation.py packages/pipeline/tests/test_org_isolation.py --tb=short` passed all 208 tests.
- `python -B -m pytest -q packages/pipeline/tests packages/runtime/tests --tb=line` started as a separate regression run. See the issue handoff for the final result.
- `git diff --check` passed.
