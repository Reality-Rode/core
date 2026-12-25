"""RealityRode Measurement & Telemetry.

Primary metrics (computed from local JSON fixtures):

1. Retrospective catch rate = (production failures where similar eval failed) / total production failures
2. Eval-to-prod correlation = Pearson r between eval_score and verified_success (0/1) by task_id
   (tiny in-package Pearson implementation)
3. Knowledge consultation rate = fraction of runs with >=1 used=true consultation
4. Verified task success rate = fraction of production outcomes with verified_success=true
5. Silent failure rate = fraction with silent_failure=true
6. Judge calibration = accuracy((judge_score>=0.5) == ground_truth) + mean bias (judge_score - truth)
"""
from .metrics import (
    EvalRun,
    ProductionOutcome,
    KnowledgeConsult,
    JudgeLabel,
    compute_all_metrics,
    export_dashboard,
)
__all__ = [
    "EvalRun",
    "ProductionOutcome",
    "KnowledgeConsult",
    "JudgeLabel",
    "compute_all_metrics",
    "export_dashboard",
]
