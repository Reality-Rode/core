---
id: policy-destructive-ops
type: policy
source: internal
owner: security-team
confidence: 0.95
effective_from: 2026-12-24
effective_to: null
supersedes: null
tags:
- security
- git
---

Never run git push --force, git reset --hard, git clean, rm -rf, or history rewrites without explicit approval.
