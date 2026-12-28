---
id: note-eval-on-dashboard
type: procedure
source: internal
owner: system
confidence: 0.9
effective_from: 2026-01-01
tags: [process]
required_ids: []
allowed_tags: []
forbidden: []
---

An eval is not done when it only exists as a test. Register it in the pipeline export that writes dashboard/public/data/evals.json. The passed field must be the real result. Re-run the export so the Evals page shows whether the check is being hit.
