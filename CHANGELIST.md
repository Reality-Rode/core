## Summary

Demonstrate a boundary that separates a worker from the operator, its credentials and the network, using synthetic work only. Refs [#106](https://github.com/Reality-Rode/core/issues/106).

## Changes

- [`packages/pipeline/src/pipeline/worker_boundary.py:L55-L183`](https://github.com/Reality-Rode/core/blob/feat/worker-boundary-106/packages/pipeline/src/pipeline/worker_boundary.py#L55-L183) decides each request from a grant the operator tied to one connection. A worker and an evidence writer each get only their own operations, and neither receives a token.
- [`packages/pipeline/src/pipeline/worker_boundary.py:L48-L52`](https://github.com/Reality-Rode/core/blob/feat/worker-boundary-106/packages/pipeline/src/pipeline/worker_boundary.py#L48-L52) keeps the credential on the host. Only the reply can reach a worker.
- [`packages/pipeline/src/pipeline/worker_boundary.py:L240-L260`](https://github.com/Reality-Rode/core/blob/feat/worker-boundary-106/packages/pipeline/src/pipeline/worker_boundary.py#L240-L260) tests the user, privileges, network, host files and environment from inside a new container.
- [`packages/pipeline/src/pipeline/worker_boundary.py:L270-L319`](https://github.com/Reality-Rode/core/blob/feat/worker-boundary-106/packages/pipeline/src/pipeline/worker_boundary.py#L270-L319) starts nothing if a control is missing. The work stays with a supervising operator.
- [`packages/pipeline/tests/test_worker_boundary.py:L1-L270`](https://github.com/Reality-Rode/core/blob/feat/worker-boundary-106/packages/pipeline/tests/test_worker_boundary.py#L1-L270) runs the permission matrix before and after revocation and restart.
- [`.github/workflows/ci.yml`](https://github.com/Reality-Rode/core/blob/feat/worker-boundary-106/.github/workflows/ci.yml) downloads one pinned Python image, so GitHub runs the container tests on each change.
- [`docs/plans/organization-runtime.md`](https://github.com/Reality-Rode/core/blob/feat/worker-boundary-106/docs/plans/organization-runtime.md#worker-boundary) lists the identities and the supported and unsupported environments.

## Why

Managed steps rely on a trusted operator watching them. Unattended work needs controls that hold even if the program misbehaves, and proof that they do.

## Subsystem Impact

This adds a local command, `python -m pipeline.worker_boundary`. Managed workflows do not use the boundary and no permission changes. The pipeline tests on GitHub now need Docker, which its Linux runners include.

## Verification

On Linux with Python 3.12 and Docker 29.10.2:

- The 16 new test cases pass, including the matrix through real containers.
- Turning off or weakening one protection at a time makes the matching control fail.
- GitHub found a cleanup check that ran too early when a run reached its time limit. A new test reproduces it, and cleanup now waits until the container is gone.
- A container with a network reaches a test server. The isolated one does not.
- A code review found nine problems, including a credential with quotes that could pass through and a failed program that looked successful. All nine are fixed. A service must still set its own time limit, because the broker cannot interrupt a call.

## Remaining work

Issue #106 stays open for an independent security review. Codex and Claude Code steps stay supervised, because they need a gateway that reaches only their model service. Docker Desktop on Windows and macOS is untested.
