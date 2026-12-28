# Managed patch artifacts

A `patch-v1` artifact proposes complete UTF-8 file contents against the committed Git HEAD pinned when the run starts. The controller derives the assignment, baseline and effective permissions from its run state. It passes those values and the submitted artifact bytes to the broker. Worker processes have no direct checkout access.

```json
{
  "version": "patch-v1",
  "assignment_id": "assignment-123",
  "baseline_head": "9e1d21b7a78c3ca36a1142ce3174c967fa8a2cd8",
  "operations": [
    {"kind": "modify", "path": "src/fixture.txt", "content": "Updated fixture\n"},
    {"kind": "create", "path": "src/sample.txt", "content": ""},
    {"kind": "delete", "path": "src/retired.txt"}
  ]
}
```

An artifact carries 1–128 operations and is at most 256,000 bytes. Paths use forward slashes and target ordinary files in existing directories. The assignment's claims and effective policy must both permit every operation. Create and modify supply exact UTF-8 bytes, including line endings. Delete supplies only a path. The broker refuses duplicate keys, overlapping operations, unsafe paths, links, Git metadata, and operations that conflict with the baseline. Committed baselines containing submodules, links or paths that differ only by case are unsupported.

The broker pins the committed baseline as a standalone Git pack in trusted storage. Application imports that pack into a fresh checkout, preflights the entire edit set, applies file changes and verifies the resulting Git delta, including ignored and untracked files. Git runs with a scrubbed Git environment, a fresh local configuration, disabled hooks and no shell. The candidate and its receipt are published together after inspection. The receipt digest binds the assignment snapshot, baseline commit, exact patch bytes, changed paths and resulting file data.

The controller retains the candidate reference under its organization data directory and can reverify it before accepting independent evidence. Identical requests reuse and inspect the existing candidate. Verification refuses missing or modified candidates without silently restoring them. A failed preparation cleans its staging directory during normal process execution. A process interruption can leave an unpublished staging directory for host cleanup. The candidate remains in broker storage and is never merged into the source checkout by this operation.
