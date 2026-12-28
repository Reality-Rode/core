---
id: game-delivery
type: workflow
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [workflow]
steps:
  - role-producer
  - role-game-designer
  - role-gameplay-engineer
  - role-ui-effects-artist
  - role-qa-tester
  - role-reviewer
  - role-security-reviewer
rework_roles: [role-qa-tester, role-reviewer, role-security-reviewer]
rework_target: role-producer
---

Begin with a human director's approved brief. The producer records dependencies, assigned paths, budgets, and acceptance checks. Design defines measurable behavior before gameplay and presentation agree on their shared readiness signal. Assign a single owner to shared scene files and serialize overlapping work.

QA independently replays the frozen inputs against the integrated candidate. QA and both reviewers return defects to the producer for triage and bounded rework. Gameplay handles timing and collision, UI handles visibility, and the director settles ambiguities in intent. Rebuild and rerun affected and integrated checks against the new revision.

After independent code and security review, submit the candidate revision, evidence, and findings for the human director's playtest and decision. The director's decision is recorded against the exact build. Agents have no merge, store upload, or release authority.
