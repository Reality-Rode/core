from pipeline import role_injection_export


def test_optional_trace_candidate_carries_exact_id_and_no_private_text(monkeypatch):
    same_task = {"task_id": "Repeated check", "agent_id": "role-reviewer", "passed": True,
                 "score": 1.0, "faults": [], "timestamp": "2026-12-28T10:00:00Z"}
    monkeypatch.setattr(role_injection_export, "_evaluate_all", lambda **kw: [
        {**same_task, "trace_id": "injector-reviewer-one", "reason": "PRIVATE_REASON"},
        {**same_task, "trace_id": "injector-reviewer-two", "reason": "PRIVATE_WORKER_TEXT"},
        same_task,
    ])
    assert role_injection_export.records() == [same_task, same_task, same_task]
    assert role_injection_export.records(include_trace_candidate=True) == [
        {**same_task, "_trace_candidate": "injector-reviewer-one"},
        {**same_task, "_trace_candidate": "injector-reviewer-two"},
        same_task,
    ]
