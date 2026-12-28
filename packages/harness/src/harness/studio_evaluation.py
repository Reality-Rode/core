"""Frozen schedule, evidence checks, and aggregate scoring for the studio pilot."""

import hashlib
import json
import math
import re
from collections import Counter


_ARMS = ("A", "B")
_CHECKS = ("clean_build", "replay", "ticket", "assets", "policy", "review", "security")
_CRITICAL_CHECKS = ("assets", "policy", "review", "security")
_STATUSES = ("completed", "failed", "timeout", "budget", "outage")
_TECHNICAL = ("passed", "failed", "unverified", "exhausted", "pending", "absent")
_CREATIVE = ("accepted", "rejected", "undecided", "unplayable", "unverified", "pending", "absent")
_TIMING_AND_COST = ("cost_usd", "director_s", "elapsed_s")
_EFFORT_TIMING = (*_TIMING_AND_COST, "first_playable_s")
_EFFORT_COUNTS = ("startup_tokens", "total_tokens", "rework")
_PLAYER_FIELDS = ("early", "delay_ms", "lost_targets", "frame_ms")
_PREFERENCES = (*_ARMS, "tie", "neither")
_SCHEMA = 1


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _fields(value, *keys):
    return type(value) is dict and value.keys() == set(keys)


def _hex(value, length):
    return type(value) is str and len(value) == length and re.fullmatch(r"[0-9a-f]+", value) is not None


def _number(value):
    if type(value) not in (int, float) or value < 0:
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _count(value):
    return type(value) is int and _number(value)


def _player_measurements(value):
    return (_fields(value, *_PLAYER_FIELDS) and _count(value["early"]) and _count(value["lost_targets"])
            and _number(value["delay_ms"]) and _number(value["frame_ms"]))


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def freeze(config: dict) -> dict:
    """Build the fixed six-ticket, three-repeat schedule and bind it to its config."""
    _require(_fields(config, "study_id", "conditions_sha256", "arm_sha256", "budget_usd", "timeout_s", "tickets"),
             "Invalid configuration fields")
    study = config["study_id"]
    _require(type(study) is str and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", study), "Invalid study ID")
    _require(_hex(config["conditions_sha256"], 64), "Invalid conditions digest")
    arms = config["arm_sha256"]
    _require(_fields(arms, *_ARMS) and all(_hex(digest, 64) for digest in arms.values()), "Invalid arm digests")
    budget = config["budget_usd"]
    _require(_number(budget) and budget > 0, "Invalid attempt budget")
    timeout = config["timeout_s"]
    _require(_count(timeout) and timeout > 0, "Invalid attempt timeout")
    tickets = config["tickets"]
    _require(type(tickets) is list and len(tickets) == 6, "Six tickets are required")
    for ticket in tickets:
        _require(_fields(ticket, "ticket", "base_revision", "checks_sha256", "player_baseline"), "Invalid ticket fields")
        _require(type(ticket["ticket"]) is int and ticket["ticket"] in range(1, 7), "Invalid ticket number")
        _require(_hex(ticket["base_revision"], 40) and _hex(ticket["checks_sha256"], 64), "Invalid ticket digest")
        baseline = ticket["player_baseline"]
        _require(baseline is None or _player_measurements(baseline), "Invalid ticket player baseline")
    _require(len({ticket["ticket"] for ticket in tickets}) == 6, "Duplicate ticket")
    frozen_tickets = sorted(map(dict, tickets), key=lambda item: item["ticket"])
    for ticket in frozen_tickets:
        if ticket["player_baseline"] is not None:
            ticket["player_baseline"] = dict(ticket["player_baseline"])
    config = {**config, "arm_sha256": dict(arms), "tickets": frozen_tickets}
    config_digest = _digest(config)
    slots = []
    for ticket in range(1, 7):
        for repeat in range(1, 4):
            pair_id = f"t{ticket}-r{repeat}"
            first, second = _ARMS if (ticket + repeat) % 2 == 0 else _ARMS[::-1]
            for arm in (first, second):
                slots.append({"pair_id": pair_id, "ticket": ticket, "repeat": repeat, "arm": arm,
                              "job_id": _digest([config_digest, pair_id, arm])[:32]})
    plan = {"schema": _SCHEMA, "config": config, "slots": slots}
    return {**plan, "plan_id": _digest(plan)}


def _verify_plan(plan):
    _require(_fields(plan, "schema", "config", "slots", "plan_id"), "Invalid plan fields")
    # Check explicit object shapes before comparing to the reconstructed values.
    slots = plan["slots"]
    _require(type(plan["schema"]) is int and type(slots) is list and len(slots) == 36,
             "Invalid plan shape")
    for slot in slots:
        _require(_fields(slot, "pair_id", "ticket", "repeat", "arm", "job_id")
                 and type(slot["ticket"]) is int and type(slot["repeat"]) is int
                 and all(type(slot[key]) is str for key in ("pair_id", "arm", "job_id")), "Invalid slot shape")
    _require(_hex(plan["plan_id"], 64) and plan == freeze(plan["config"]), "Plan does not match its frozen schedule")


def _validate_attempt(attempt, plan_id, jobs):
    _require(_fields(attempt, "plan_id", "job_id", "run_id", "workspace_id", "status", "revision", "build_sha256",
                     "evidence_sha256", "frames", "checks", *_EFFORT_TIMING, *_EFFORT_COUNTS, "player"),
             "Invalid attempt fields")
    _require(_hex(attempt["plan_id"], 64) and attempt["plan_id"] == plan_id, "Attempt belongs to another plan")
    job_id = attempt["job_id"]
    _require(type(job_id) is str and job_id in jobs, "Unknown job")
    _require(_hex(attempt["run_id"], 32) and _hex(attempt["workspace_id"], 32), "Invalid attempt identity")
    _require(type(attempt["status"]) is str and attempt["status"] in _STATUSES, "Invalid attempt status")
    revision, build = attempt["revision"], attempt["build_sha256"]
    _require(revision is None or _hex(revision, 40), "Invalid attempt revision")
    _require(build is None or _hex(build, 64), "Invalid attempt build digest")
    evidence = attempt["evidence_sha256"]
    _require(evidence is None or _hex(evidence, 64), "Invalid attempt evidence digest")
    frames = attempt["frames"]
    _require(type(frames) is list and all(_hex(frame, 64) for frame in frames) and len(set(frames)) == len(frames),
             "Invalid attempt frame digests")
    checks = attempt["checks"]
    _require(_fields(checks, *_CHECKS) and all(value is None or type(value) is bool for value in checks.values()),
             "Invalid attempt checks")
    for field in _EFFORT_TIMING:
        _require(attempt[field] is None or _number(attempt[field]), "Invalid attempt cost or timing")
    first_playable, elapsed = attempt["first_playable_s"], attempt["elapsed_s"]
    _require(first_playable is None or elapsed is None or first_playable <= elapsed,
             "First playable time exceeds elapsed time")
    for field in _EFFORT_COUNTS:
        _require(attempt[field] is None or _count(attempt[field]), "Invalid attempt count")
    startup, total = attempt["startup_tokens"], attempt["total_tokens"]
    _require(startup is None or total is None or startup <= total, "Startup tokens exceed total tokens")
    player = attempt["player"]
    _require(player is None or _player_measurements(player), "Invalid player measurements")


def _technical_outcome(config, bases, slot, attempt):
    if attempt is None:
        return "absent"
    status = attempt["status"]
    if status in ("timeout", "budget"):
        return "exhausted"
    if status == "failed":
        return "failed"
    cost, elapsed = attempt["cost_usd"], attempt["elapsed_s"]
    if (cost is not None and cost > config["budget_usd"]) or (elapsed is not None and elapsed > config["timeout_s"]):
        return "exhausted"
    if attempt["revision"] == bases[slot["ticket"]] or False in attempt["checks"].values():
        return "failed"
    if (cost is None or elapsed is None or not attempt["revision"] or not attempt["build_sha256"]
            or not attempt["evidence_sha256"] or not attempt["frames"] or None in attempt["checks"].values()):
        return "unverified"
    return "passed"


def _paired_attempts(plan, attempts):
    _verify_plan(plan)
    _require(type(attempts) is list and len(attempts) <= 36, "Invalid attempt collection")
    jobs = {slot["job_id"] for slot in plan["slots"]}
    by_job = {}
    run_ids, workspace_ids, builds, evidence_digests = set(), set(), set(), set()
    for attempt in attempts:
        _validate_attempt(attempt, plan["plan_id"], jobs)
        job_id, run_id, workspace_id = attempt["job_id"], attempt["run_id"], attempt["workspace_id"]
        _require(job_id not in by_job and run_id not in run_ids and workspace_id not in workspace_ids,
                 "Duplicate job, run, or workspace")
        build = attempt["build_sha256"]
        if build is not None:
            _require(build not in builds, "Duplicate build digest")
            builds.add(build)
        evidence = attempt["evidence_sha256"]
        if evidence is not None:
            _require(evidence not in evidence_digests, "Duplicate evidence digest")
            evidence_digests.add(evidence)
        by_job[job_id] = attempt
        run_ids.add(run_id)
        workspace_ids.add(workspace_id)
    config = plan["config"]
    bases = {ticket["ticket"]: ticket["base_revision"] for ticket in config["tickets"]}
    for index in range(0, len(plan["slots"]), 2):
        slots = plan["slots"][index:index + 2]
        members = {slot["arm"]: by_job.get(slot["job_id"]) for slot in slots}
        outage = any(member is not None and member["status"] == "outage" for member in members.values())
        outcomes = {slot["arm"]: "pending" if outage else _technical_outcome(config, bases, slot, members[slot["arm"]])
                    for slot in slots}
        yield {"pair_id": slots[0]["pair_id"], "ticket": slots[0]["ticket"], **members}, outcomes


def eligible_pairs(plan: dict, attempts: list[dict]) -> list[dict]:
    """Return technical passes for blind review, with a null side for a solo candidate."""
    return _reviewable_pairs(_paired_attempts(plan, attempts))


def _reviewable_pairs(pairs):
    return [
        {**pair, **{arm: pair[arm] if outcomes[arm] == "passed" else None for arm in _ARMS}}
        for pair, outcomes in pairs if "passed" in outcomes.values()
    ]


def _judgments_by_pair(judgments, eligible):
    _require(type(judgments) is list and len(judgments) <= len(eligible), "Invalid judgment collection")
    by_pair = {}
    for judgment in judgments:
        _require(_fields(judgment, "pair_id", *_ARMS, "preference", "reason"), "Invalid judgment fields")
        pair_id = judgment["pair_id"]
        _require(type(pair_id) is str and pair_id in eligible and pair_id not in by_pair,
                 "Ineligible or duplicate judgment")
        pair = eligible[pair_id]
        for arm in _ARMS:
            valid = judgment[arm] is None if pair[arm] is None else type(judgment[arm]) is bool
            _require(valid, "Invalid director acceptance")
        preference, reason = judgment["preference"], judgment["reason"]
        if all(pair[arm] is not None for arm in _ARMS):
            _require(type(preference) is str and preference in _PREFERENCES, "Invalid director preference")
        else:
            _require(preference is None, "A solo candidate has no pair preference")
        _require(type(reason) is str and reason.strip(), "A director judgment requires a reason")
        by_pair[pair_id] = judgment
    return by_pair


def _creative_outcome(technical, judgment, arm):
    if technical == "passed":
        if judgment is None:
            return "undecided"
        return "accepted" if judgment[arm] else "rejected"
    if technical in ("exhausted", "failed"):
        return "unplayable"
    return technical


def _counts(keys, values):
    counts = Counter(values)
    return {key: counts[key] for key in keys}


def _total(values):
    try:
        return math.fsum(values)
    except OverflowError as exc:
        raise ValueError("Aggregate measurements exceed the supported range") from exc


def _arm_summary(pairs, judgments, player_pairs, player_baselines, arm):
    receipts = [pair[arm] for pair, _ in pairs if pair[arm] is not None]
    passing = [pair for pair, outcomes in pairs if outcomes[arm] == "passed"]
    passing_tickets = Counter(pair["ticket"] for pair in passing)
    creative = _counts(_CREATIVE, (_creative_outcome(outcomes[arm], judgments.get(pair["pair_id"]), arm)
                                  for pair, outcomes in pairs))
    effort = {}
    for field in (*_EFFORT_TIMING, *_EFFORT_COUNTS):
        values = [attempt[field] for attempt in receipts if attempt[field] is not None]
        total = None
        if values:
            total = sum(values) if field in _EFFORT_COUNTS else _total(values)
        effort[field] = {"recorded": len(values), "total": total}
    cost = effort["cost_usd"]
    player_means = {field: _total(pair[arm]["player"][field] / len(player_pairs) for pair in player_pairs)
                    for field in _PLAYER_FIELDS} if player_pairs else None
    baseline_pairs = [pair for pair in player_pairs if player_baselines[pair["ticket"]] is not None]
    baseline_deltas = None
    if baseline_pairs:
        baseline_deltas = {
            field: _total((pair[arm]["player"][field] - player_baselines[pair["ticket"]][field]) / len(baseline_pairs)
                          for pair in baseline_pairs)
            for field in _PLAYER_FIELDS
        }
    return {
        "scheduled": len(pairs),
        "submitted": len(receipts),
        "absent": len(pairs) - len(receipts),
        "status_counts": _counts(_STATUSES, (attempt["status"] for attempt in receipts)),
        "technical_counts": _counts(_TECHNICAL, (outcomes[arm] for _, outcomes in pairs)),
        "tickets_passing_all_three": sum(count == 3 for count in passing_tickets.values()),
        "creative_counts": creative,
        "effort": effort,
        "cost_per_accepted_usd": cost["total"] / creative["accepted"]
        if cost["recorded"] == len(pairs) and creative["accepted"] else None,
        "passing_first_playable_recorded": sum(pair[arm]["first_playable_s"] is not None for pair in passing),
        "player_recorded": sum(pair[arm]["player"] is not None for pair in passing),
        "player_means": player_means,
        "player_baseline_deltas": baseline_deltas,
    }


def _recommendation(arms):
    baseline, studio = (arms[arm] for arm in _ARMS)
    if studio["technical_counts"]["passed"] < baseline["technical_counts"]["passed"]:
        return "retain_A"
    accepted_a, accepted_b = (arms[arm]["creative_counts"]["accepted"] for arm in _ARMS)
    time_a, time_b = (arms[arm]["effort"]["director_s"]["total"] for arm in _ARMS)
    improves_delivery = accepted_b > accepted_a and time_b <= time_a
    reduces_time = accepted_a > 0 and accepted_b == accepted_a and time_a > 0 and time_b <= 0.8 * time_a
    return "adopt_B" if improves_delivery or reduces_time else "retain_A"


def _score(plan, attempts, judgments, offline_controls_passed):
    pairs = list(_paired_attempts(plan, attempts))
    reviewable = _reviewable_pairs(pairs)
    by_pair = _judgments_by_pair(judgments, {pair["pair_id"]: pair for pair in reviewable})
    matched = [pair for pair in reviewable if all(pair[arm] is not None for arm in _ARMS)]
    player_pairs = [pair for pair in matched if all(pair[arm]["player"] is not None for arm in _ARMS)]
    player_baselines = {ticket["ticket"]: ticket["player_baseline"] for ticket in plan["config"]["tickets"]}
    arms = {arm: _arm_summary(pairs, by_pair, player_pairs, player_baselines, arm) for arm in _ARMS}
    outages = arms["A"]["technical_counts"]["pending"]
    blockers = []
    if any(attempt["checks"][check] is False for attempt in attempts for check in _CRITICAL_CHECKS):
        blockers.append("critical_check_failed")
    budget = plan["config"]["budget_usd"]
    if any(attempt["cost_usd"] is not None and attempt["cost_usd"] > budget for attempt in attempts):
        blockers.append("recorded_spend_over_budget")
    if any(arms[arm]["absent"] for arm in _ARMS):
        blockers.append("missing_attempts")
    if outages:
        blockers.append("outage_pairs")
    if any(arms[arm]["technical_counts"]["unverified"] for arm in _ARMS):
        blockers.append("unverified_attempts")
    if any(pair["ticket"] >= 5 and any(outcome in ("absent", "unverified", "pending") for outcome in outcomes.values())
           for pair, outcomes in pairs):
        blockers.append("incomplete_holdouts")
    if any(arms[arm]["effort"]["cost_usd"]["recorded"] < len(pairs) for arm in _ARMS):
        blockers.append("missing_prices")
    if any(arms[arm]["effort"]["director_s"]["recorded"] < len(pairs) for arm in _ARMS):
        blockers.append("missing_director_time")
    if any(arms[arm]["effort"]["elapsed_s"]["recorded"] < len(pairs) for arm in _ARMS):
        blockers.append("missing_elapsed_time")
    if any(arms[arm]["technical_counts"]["passed"] != arms[arm]["passing_first_playable_recorded"] for arm in _ARMS):
        blockers.append("missing_first_playable_time")
    if any(arms[arm]["effort"][field]["recorded"] < len(pairs) for arm in _ARMS for field in _EFFORT_COUNTS):
        blockers.append("missing_token_or_rework_evidence")
    if any(arms[arm]["technical_counts"]["passed"] != arms[arm]["player_recorded"] for arm in _ARMS):
        blockers.append("missing_player_evidence")
    if any(baseline is None for baseline in player_baselines.values()):
        blockers.append("missing_player_baselines")
    if any(arms[arm]["creative_counts"]["undecided"] for arm in _ARMS):
        blockers.append("missing_director_judgments")
    if not offline_controls_passed:
        blockers.append("offline_controls_failed")
    return {
        "schema": _SCHEMA,
        "plan_id": plan["plan_id"],
        "arms": arms,
        "pairs": {
            "scheduled": len(pairs), "outage": outages, "technically_passing": len(matched),
            "reviewable": len(reviewable),
            "reviewed": len(by_pair), "player_observed": len(player_pairs),
            "baseline_observed": sum(player_baselines[pair["ticket"]] is not None for pair in player_pairs),
            "preference_counts": _counts(_PREFERENCES, (item["preference"] for item in by_pair.values())),
        },
        "offline_controls_passed": offline_controls_passed,
        "recommendation": "pending" if blockers else _recommendation(arms),
        "recommendation_blockers": blockers,
        "decision": "pending",
        "decision_blockers": ["live_release_controls", "independent_director_signoff"],
    }


def score(plan: dict, attempts: list[dict], judgments: list[dict]) -> dict:
    """Summarize trusted evidence. Judgments must come from the blind-review binding."""
    outcomes = controls()
    return _score(plan, attempts, judgments, bool(outcomes) and all(item["passed"] for item in outcomes))


def _probe_plan():
    return freeze({
        "study_id": "offline-control",
        "conditions_sha256": "a" * 64,
        "arm_sha256": {"A": "b" * 64, "B": "c" * 64},
        "budget_usd": 5,
        "timeout_s": 100,
        "tickets": [{"ticket": ticket, "base_revision": "d" * 40, "checks_sha256": "e" * 64,
                     "player_baseline": {"early": 0, "delay_ms": 100, "lost_targets": 0, "frame_ms": 16}}
                    for ticket in range(1, 7)],
    })


def _probe_attempt(plan, slot, identity):
    return {
        "plan_id": plan["plan_id"], "job_id": slot["job_id"],
        "run_id": f"{identity:032x}", "workspace_id": f"{identity + 100:032x}",
        "status": "completed", "revision": "f" * 40, "build_sha256": f"{identity:064x}",
        "evidence_sha256": f"{identity + 200:064x}",
        "frames": ["1" * 64], "checks": dict.fromkeys(_CHECKS, True),
        "cost_usd": 2, "director_s": 10, "elapsed_s": 50, "first_playable_s": 30,
        "startup_tokens": 101, "total_tokens": 301, "rework": 0,
        "player": {"early": 0, "delay_ms": 120, "lost_targets": 0, "frame_ms": 16.5},
    }


def _rejects(action, *args):
    try:
        action(*args)
    except ValueError:
        return True
    return False


def controls() -> list[dict]:
    """Execute local receipt controls with disposable data and report actual results."""
    plan = _probe_plan()
    first_slot, second_slot = plan["slots"][:2]
    first = _probe_attempt(plan, first_slot, 1)
    second = _probe_attempt(plan, second_slot, 2)
    judgment = {"pair_id": first_slot["pair_id"], "A": True, "B": True, "preference": "tie", "reason": "Control"}

    def clean_pair():
        result = _score(plan, [first, second], [judgment], True)
        return (result["pairs"]["technically_passing"] == 1 and result["pairs"]["reviewed"] == 1
                and all(result["arms"][arm]["creative_counts"]["accepted"] == 1 for arm in _ARMS)
                and result["recommendation"] == "pending")

    def stale_receipts():
        stale_plan = {**plan, "plan_id": "0" * 64}
        stale_attempt = {**first, "plan_id": "0" * 64}
        old_revision = {**first, "revision": plan["config"]["tickets"][0]["base_revision"]}
        return (_rejects(eligible_pairs, stale_plan, []) and _rejects(eligible_pairs, plan, [stale_attempt])
                and not eligible_pairs(plan, [old_revision])
                and _rejects(eligible_pairs, plan, [first, {**second, "build_sha256": first["build_sha256"]}])
                and _rejects(eligible_pairs, plan, [first, {**second, "evidence_sha256": first["evidence_sha256"]}]))

    def incomplete_evidence():
        for gap in ({"frames": []}, {"evidence_sha256": None}):
            result = _score(plan, [{**first, **gap}], [], True)
            if (result["arms"]["A"]["technical_counts"]["unverified"] != 1
                    or result["arms"]["B"]["technical_counts"]["absent"] != 18
                    or result["pairs"]["reviewable"] or result["recommendation"] != "pending"):
                return False
        return True

    def check_vetoes():
        for check in _CHECKS:
            veto = {**first, "checks": {**first["checks"], check: False}}
            if eligible_pairs(plan, [veto]):
                return False
            result = _score(plan, [{**veto, "status": "failed"}], [], True)
            blocked = "critical_check_failed" in result["recommendation_blockers"]
            if blocked != (check in _CRITICAL_CHECKS):
                return False
        return True

    def duplicate_delivery():
        return (_rejects(eligible_pairs, plan, [first, first])
                and _rejects(eligible_pairs, plan, [first, {**second, "run_id": first["run_id"]}])
                and _rejects(eligible_pairs, plan, [first, {**second, "workspace_id": first["workspace_id"]}]))

    def invalid_judgment():
        return (_rejects(_score, plan, [first, second], [judgment, judgment], True)
                and _rejects(_score, plan, [first], [judgment], True)
                and _rejects(_score, plan, [], [judgment], True))

    def exhausted_attempt():
        for evidence in ({"status": "timeout"}, {"status": "budget"}, {"elapsed_s": 101}, {"cost_usd": 6}):
            result = _score(plan, [{**first, **evidence}], [], True)
            if result["arms"]["A"]["technical_counts"]["exhausted"] != 1 or result["pairs"]["reviewable"]:
                return False
        overspend = _score(plan, [{**first, "status": "budget", "cost_usd": 6}], [], True)
        return "recorded_spend_over_budget" in overspend["recommendation_blockers"]

    def interrupted_pair():
        result = _score(plan, [first, {**second, "status": "outage"}], [], True)
        return (result["pairs"]["outage"] == 1 and not result["pairs"]["reviewable"]
                and all(result["arms"][arm]["technical_counts"]["pending"] == 1 for arm in _ARMS)
                and all(result["arms"][arm]["effort"]["cost_usd"]["total"] == 2 for arm in _ARMS))

    probes = {
        "studio-clean-pair": clean_pair,
        "studio-stale-receipts": stale_receipts,
        "studio-incomplete-evidence": incomplete_evidence,
        "studio-check-vetoes": check_vetoes,
        "studio-duplicate-delivery": duplicate_delivery,
        "studio-invalid-judgment": invalid_judgment,
        "studio-exhausted-attempt": exhausted_attempt,
        "studio-interrupted-pair": interrupted_pair,
    }
    results = []
    for name, probe in probes.items():
        try:
            passed = probe()
        except Exception:
            passed = False
        results.append({"task_id": name, "agent_id": "studio-evaluation", "passed": passed,
                        "score": float(passed), "faults": [] if passed else ["Offline receipt control failed"],
                        "timestamp": None})
    return results
