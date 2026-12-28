---
id: game-delivery-collaborative
type: workflow
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [workflow, game-development, collaboration]
schema_version: 2
active: true
default: false
name: Game Delivery Collaborative
preview_only: true
steps:
- step_id: producer
  role_id: role-producer
  required_policy_ids: [policy-studio-authorization, policy-secrets, policy-destructive-ops, policy-assigned-paths, policy-native-delegation]
  exclusive_paths: []
  output_contract: ticket-assignments-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: game-designer
  role_id: role-game-designer
  required_policy_ids: [policy-studio-authorization, policy-secrets, policy-destructive-ops, policy-assigned-paths]
  exclusive_paths: []
  output_contract: measurable-design-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: gameplay-engineer
  role_id: role-gameplay-engineer
  required_policy_ids: [policy-studio-authorization, policy-secrets, policy-destructive-ops, policy-auth, policy-assigned-paths, policy-dependency-verification, policy-test-integrity]
  exclusive_paths: []
  output_contract: gameplay-implementation-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: ui-effects-artist
  role_id: role-ui-effects-artist
  required_policy_ids: [policy-studio-authorization, policy-secrets, policy-destructive-ops, policy-assigned-paths, policy-asset-provenance]
  exclusive_paths: []
  output_contract: presentation-implementation-v1
  required_checks: [artifact-nonempty]
  attempt_limit: 3
- step_id: qa-tester
  role_id: role-qa-tester
  required_policy_ids: [policy-studio-authorization, policy-secrets, policy-destructive-ops, policy-test-integrity, policy-assigned-paths]
  exclusive_paths: []
  output_contract: independent-replay-v1
  required_checks: [trusted-test]
  attempt_limit: 3
- step_id: reviewer
  role_id: role-reviewer
  required_policy_ids: [policy-studio-authorization, policy-secrets, policy-destructive-ops, policy-test-integrity]
  exclusive_paths: []
  output_contract: review-v1
  required_checks: [trusted-review]
  attempt_limit: 3
- step_id: security-reviewer
  role_id: role-security-reviewer
  required_policy_ids: [policy-studio-authorization, policy-secrets, policy-destructive-ops, policy-auth, policy-dependency-verification, policy-asset-provenance]
  exclusive_paths: []
  output_contract: security-review-v1
  required_checks: [trusted-security]
  attempt_limit: 3
communication:
  default: deny
  edges:
  - from_step_id: producer
    to_step_id: game-designer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: producer
    to_step_id: gameplay-engineer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: producer
    to_step_id: ui-effects-artist
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: producer
    to_step_id: qa-tester
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: producer
    to_step_id: reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: producer
    to_step_id: security-reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: game-designer
    to_step_id: producer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: game-designer
    to_step_id: gameplay-engineer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: game-designer
    to_step_id: ui-effects-artist
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: game-designer
    to_step_id: qa-tester
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: game-designer
    to_step_id: reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: game-designer
    to_step_id: security-reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: gameplay-engineer
    to_step_id: producer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: gameplay-engineer
    to_step_id: game-designer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: gameplay-engineer
    to_step_id: ui-effects-artist
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: gameplay-engineer
    to_step_id: qa-tester
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: gameplay-engineer
    to_step_id: reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: gameplay-engineer
    to_step_id: security-reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: ui-effects-artist
    to_step_id: producer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: ui-effects-artist
    to_step_id: game-designer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: ui-effects-artist
    to_step_id: gameplay-engineer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: ui-effects-artist
    to_step_id: qa-tester
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: ui-effects-artist
    to_step_id: reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: ui-effects-artist
    to_step_id: security-reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: qa-tester
    to_step_id: producer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: qa-tester
    to_step_id: game-designer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: qa-tester
    to_step_id: gameplay-engineer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: qa-tester
    to_step_id: ui-effects-artist
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: qa-tester
    to_step_id: reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: qa-tester
    to_step_id: security-reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: reviewer
    to_step_id: producer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: reviewer
    to_step_id: game-designer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: reviewer
    to_step_id: gameplay-engineer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: reviewer
    to_step_id: ui-effects-artist
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: reviewer
    to_step_id: qa-tester
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: reviewer
    to_step_id: security-reviewer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: security-reviewer
    to_step_id: producer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: security-reviewer
    to_step_id: game-designer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: security-reviewer
    to_step_id: gameplay-engineer
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: security-reviewer
    to_step_id: ui-effects-artist
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: security-reviewer
    to_step_id: qa-tester
    kinds: [question, answer, feedback]
    max_rounds: 4
    max_body_bytes: 4096
  - from_step_id: security-reviewer
    to_step_id: reviewer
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

This is a dashboard example only. The producer starts from the director-approved brief and records revision, owners, assigned paths, dependencies, budgets, and acceptance checks. Design defines measurable behavior and readiness before gameplay and presentation work. Shared scene edits have one owner and are serialized.

Each role can ask questions, answer open questions and send feedback to the other six roles. Each direction allows four messages per attempt, up to 4096 bytes each. Messaging leaves work ownership unchanged. QA independently replays frozen inputs on the integrated candidate. Code and security reviews remain independent. The producer triages findings, assigns bounded rework, and sends intent or acceptance questions to the director.

The producer submits the exact candidate and evidence for the human director's playtest and decision. Agents have no merge, upload, publication, or release authority.
