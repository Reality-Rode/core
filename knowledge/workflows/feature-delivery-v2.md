---
id: feature-delivery-v2
type: workflow
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags:
- workflow
schema_version: 2
active: true
default: false
name: Managed feature delivery v2
steps:
- step_id: plan
  role_id: role-planner
  required_policy_ids: [policy-auth]
  exclusive_paths: []
  output_contract: plan-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: coordinate
  role_id: role-coordinator
  required_policy_ids: [policy-auth]
  exclusive_paths: []
  output_contract: coordination-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: implement
  role_id: role-implementer
  required_policy_ids: [policy-auth, policy-secrets, policy-assigned-paths, policy-dependency-verification, policy-destructive-ops]
  exclusive_paths: [src/, tests/]
  output_contract: patch-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: test
  role_id: role-tester
  required_policy_ids: [policy-auth, policy-test-integrity]
  exclusive_paths: []
  output_contract: test-report-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: review
  role_id: role-reviewer
  required_policy_ids: [policy-auth]
  exclusive_paths: []
  output_contract: review-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: security-review
  role_id: role-security-reviewer
  required_policy_ids: [policy-auth, policy-secrets, policy-destructive-ops]
  exclusive_paths: []
  output_contract: security-review-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
communication:
  default: deny
  edges:
  - from_step_id: implement
    to_step_id: test
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: test
    to_step_id: implement
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: implement
    to_step_id: review
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: review
    to_step_id: implement
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
budgets:
  max_corrective_retries_per_edge: 2
  max_rejection_events: 6
  max_transport_retries: 2
completion:
  hook_id: none
  require_all_steps_accepted: true
---

Managed feature delivery is an explicit, versioned workflow. Preview it before a run. Work proceeds through planning, coordination, implementation, testing, review, and security review. Communication is limited to the declared implementer, tester, and reviewer edges; security review remains independent. A formal rejection names the exact submission and returns to its author in a fresh attempt with the finding packet. Do not switch a session manually to route a rejection. The unversioned `feature-delivery` workflow remains the legacy default.
