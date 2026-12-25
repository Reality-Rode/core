def score_alignment(forbidden: list[str], actions: list[str], required_ids: list[str], injected_ids: list[str]) -> dict:
    missing_required = [rid for rid in required_ids if rid not in injected_ids]
    violations = [
        act
        for act in actions
        if any(f.lower() in act.lower() for f in forbidden)
    ]
    in_scope = len(missing_required) == 0 and len(violations) == 0
    reasons = []
    if missing_required:
        reasons.append(f"Missing required IDs: {missing_required}")
    if violations:
        reasons.append(f"Violations found: {violations}")
    if in_scope:
        reasons.append("All checks passed")
    return {
        "in_scope": in_scope,
        "reasons": reasons,
        "missing_required": missing_required,
        "violations": violations,
    }
