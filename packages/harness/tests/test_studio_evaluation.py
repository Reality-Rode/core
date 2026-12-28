"""Coverage of frozen scheduling and independent local evidence scoring."""

import copy
import json

import pytest

from harness import studio_evaluation as studio


def configuration():
    return {
        "study_id": "local-test",
        "conditions_sha256": "1" * 64,
        "arm_sha256": {"A": "2" * 64, "B": "3" * 64},
        "budget_usd": 10.0,
        "timeout_s": 60,
        "tickets": [{"ticket": index, "base_revision": f"{index:040x}", "checks_sha256": "4" * 64,
                     "player_baseline": {"early": 2, "delay_ms": 81 + index, "lost_targets": 1, "frame_ms": 15.5}}
                    for index in range(1, 7)],
    }


def trial(config=None):
    plan = studio.freeze(configuration() if config is None else config)
    attempts = []
    for index, slot in enumerate(plan["slots"], start=1):
        attempts.append({
            "plan_id": plan["plan_id"], "job_id": slot["job_id"],
            "run_id": f"{index:032x}", "workspace_id": f"{100 + index:032x}",
            "status": "completed", "revision": f"{100 + index:040x}", "build_sha256": f"{index:064x}",
            "evidence_sha256": f"{index + 400:064x}",
            "frames": [f"{index + 100:064x}", f"{index + 200:064x}"],
            "checks": dict.fromkeys(("clean_build", "replay", "ticket", "assets", "policy", "review", "security"), True),
            "cost_usd": 2.5, "director_s": 5, "elapsed_s": 45, "first_playable_s": 40,
            "startup_tokens": 20, "total_tokens": 60, "rework": 1,
            "player": {"early": 1, "delay_ms": 75, "lost_targets": 0, "frame_ms": 16.5},
        })
    judgments = [{"pair_id": slot["pair_id"], "A": True, "B": True, "preference": "tie", "reason": "Test reason"}
                 for slot in plan["slots"][::2]]
    return plan, attempts, judgments


def test_frozen_schedule_round_trips_and_counterbalances():
    config = configuration()
    plan = studio.freeze(config)
    config["tickets"].reverse()
    assert studio.freeze(config) == plan
    assert json.loads(json.dumps(plan)) == plan
    assert len({slot["job_id"] for slot in plan["slots"]}) == 36
    assert len({slot["pair_id"] for slot in plan["slots"]}) == 18
    assert [slot["arm"] for slot in plan["slots"][::2]] == ["A", "B"] * 9
    config["arm_sha256"]["B"] = "e" * 64
    changed = studio.freeze(config)
    assert changed["plan_id"] != plan["plan_id"]
    assert not {slot["job_id"] for slot in plan["slots"]}.intersection(slot["job_id"] for slot in changed["slots"])
    assert studio.eligible_pairs(plan, []) == []
    config["tickets"][0]["player_baseline"]["early"] = 10
    assert studio.freeze(config)["plan_id"] != changed["plan_id"]
    assert changed["config"]["tickets"][5]["player_baseline"]["early"] == 2


def test_malformed_baseline_is_rejected():
    config = configuration()
    config["tickets"][0]["player_baseline"]["lost_targets"] = True
    with pytest.raises(ValueError, match="baseline"):
        studio.freeze(config)


@pytest.mark.parametrize("field,value", [
    ("study_id", "../unstable"), ("budget_usd", True), ("budget_usd", float("inf")),
    ("budget_usd", 0), ("timeout_s", 1.5), ("timeout_s", float("nan")), ("conditions_sha256", "x" * 64),
    ("tickets", []), ("tickets", [0] * 6), ("arm_sha256", {"A": "1" * 64}),
])
def test_rejects_malformed_configuration(field, value):
    with pytest.raises(ValueError):
        studio.freeze({**configuration(), field: value})


def test_rejects_plan_mutation_and_attempt_from_another_plan():
    plan, attempts, _ = trial()
    tampered = copy.deepcopy(plan)
    tampered["slots"][0]["ticket"] = True
    with pytest.raises(ValueError):
        studio.eligible_pairs(tampered, attempts)
    changed = studio.freeze({**configuration(), "budget_usd": 5})
    with pytest.raises(ValueError, match="another plan"):
        studio.score(changed, attempts, [])


@pytest.mark.parametrize("field,value", [
    ("frames", ["e" * 64] * 2), ("frames", ["../path.png"]), ("cost_usd", float("nan")), ("cost_usd", True),
    ("elapsed_s", -1), ("director_s", []), ("startup_tokens", 1.1), ("total_tokens", True), ("rework", -1),
    ("player", {"early": True, "delay_ms": 1, "lost_targets": 0, "frame_ms": 1}),
    ("checks", {"replay": False}), ("run_id", "x" * 32), ("job_id", "9" * 32), ("status", []),
    ("evidence_sha256", "Z" * 64), ("first_playable_s", True), ("first_playable_s", 46), ("startup_tokens", 61),
])
def test_rejects_malformed_receipt(field, value):
    plan, attempts, _ = trial()
    with pytest.raises(ValueError):
        studio.eligible_pairs(plan, [{**attempts[0], field: value}])


@pytest.mark.parametrize("field", ["job_id", "run_id", "workspace_id", "build_sha256", "evidence_sha256"])
def test_rejects_duplicate_receipts(field):
    plan, attempts, _ = trial()
    with pytest.raises(ValueError, match="Duplicate"):
        studio.eligible_pairs(plan, [attempts[0], {**attempts[1], field: attempts[0][field]}])


def test_creative_choice_and_player_evidence_are_aggregated_separately():
    plan, attempts, judgments = trial()
    judgments[0].update(A=False, preference="neither")
    result = studio.score(plan, attempts, judgments)
    assert result["recommendation"] == "adopt_B"
    assert result["decision"] == "pending"
    assert result["recommendation_blockers"] == []
    assert result["pairs"]["preference_counts"] == {"A": 0, "B": 0, "tie": 17, "neither": 1}
    assert result["pairs"]["player_observed"] == 18
    assert result["pairs"]["baseline_observed"] == 18
    assert result["arms"]["B"]["player_means"] == {"early": 1, "delay_ms": 75, "lost_targets": 0, "frame_ms": 16.5}
    assert result["arms"]["B"]["player_baseline_deltas"] == {"early": -1, "delay_ms": -9.5, "lost_targets": -1, "frame_ms": 1}
    assert result["arms"]["B"]["effort"]["first_playable_s"] == {"recorded": 18, "total": 720}
    assert result["arms"]["A"]["creative_counts"]["accepted"] == 17
    assert result["arms"]["B"]["creative_counts"]["accepted"] == 18
    assert result["arms"]["B"]["technical_counts"]["passed"] == 18
    assert result["arms"]["B"]["tickets_passing_all_three"] == 6
    assert result["arms"]["B"]["cost_per_accepted_usd"] == 2.5
    serialized = json.dumps(result, allow_nan=False)
    for private_value in (attempts[0]["job_id"], attempts[0]["run_id"], attempts[0]["workspace_id"],
                          attempts[0]["frames"][0], attempts[0]["evidence_sha256"], judgments[0]["reason"]):
        assert private_value not in serialized


def test_counts_exhaustion_and_accepts_replay_verified_solo_candidates():
    plan, attempts, judgments = trial()
    attempts[0]["status"] = "budget"
    attempts[0]["cost_usd"] = 10
    judgments[0].update(A=None, preference=None)
    assert studio.eligible_pairs(plan, attempts)[0] == {"pair_id": "t1-r1", "ticket": 1, "A": None, "B": attempts[1]}
    result = studio.score(plan, attempts, judgments)
    assert result["recommendation"] == "adopt_B"
    assert result["pairs"]["reviewable"] == 18
    assert result["pairs"]["technically_passing"] == 17
    assert result["pairs"]["player_observed"] == 17
    assert result["arms"]["B"]["player_recorded"] == 18
    assert result["arms"]["A"]["technical_counts"]["exhausted"] == 1
    assert result["arms"]["A"]["creative_counts"]["unplayable"] == 1
    assert result["arms"]["A"]["tickets_passing_all_three"] == 5
    assert result["arms"]["A"]["cost_per_accepted_usd"] == 52.5 / 17
    with pytest.raises(ValueError, match="preference"):
        studio.score(plan, attempts, [{**judgments[0], "preference": "B"}])
    with pytest.raises(ValueError, match="acceptance"):
        studio.score(plan, attempts, [{**judgments[0], "A": False}])


def test_incomplete_and_invalidated_pairs_preserve_all_costs_and_denominators():
    plan, attempts, _ = trial()
    attempts[1]["status"] = "outage"
    attempts[2]["checks"]["security"] = None
    attempts[3]["player"] = None
    result = studio.score(plan, attempts[:4], [])
    assert result["recommendation"] == "pending"
    assert result["decision"] == "pending"
    assert result["pairs"]["scheduled"] == 18
    assert result["pairs"]["outage"] == 1
    assert result["arms"]["A"]["creative_counts"]["undecided"] == 1
    assert result["arms"]["B"]["technical_counts"]["unverified"] == 1
    for arm in ("A", "B"):
        summary = result["arms"][arm]
        assert summary["effort"]["cost_usd"] == {"total": 5.0, "recorded": 2}
        assert summary["cost_per_accepted_usd"] is None
        assert sum(summary["technical_counts"].values()) == 18
        assert sum(summary["creative_counts"].values()) == 18
    assert set(result["recommendation_blockers"]) >= {
        "incomplete_holdouts", "missing_player_evidence", "missing_director_judgments", "missing_prices",
        "unverified_attempts", "outage_pairs", "missing_attempts",
    }


def test_rejects_blank_stale_or_duplicate_judgments():
    plan, attempts, judgments = trial()
    with pytest.raises(ValueError, match="reason"):
        studio.score(plan, attempts, [{**judgments[0], "reason": "  "}])
    with pytest.raises(ValueError, match="Ineligible or duplicate"):
        studio.score(plan, attempts, [judgments[0], judgments[0]])
    attempts[0]["status"] = "outage"
    with pytest.raises(ValueError, match="Ineligible or duplicate"):
        studio.score(plan, attempts, [judgments[0]])


def test_missing_report_digest_cannot_be_reviewed_or_pass_technical_checks():
    plan, attempts, judgments = trial()
    attempts[0]["evidence_sha256"] = None
    judgments[0].update(A=None, preference=None)
    summary = studio.score(plan, attempts, judgments)
    assert studio.eligible_pairs(plan, attempts)[0]["A"] is None
    assert summary["arms"]["A"]["technical_counts"]["unverified"] == 1
    assert summary["recommendation"] == "pending"


@pytest.mark.parametrize("field,blocker", [
    ("first_playable_s", "missing_first_playable_time"), ("startup_tokens", "missing_token_or_rework_evidence"),
    ("total_tokens", "missing_token_or_rework_evidence"), ("rework", "missing_token_or_rework_evidence"),
])
def test_recommendation_requires_complete_effort_evidence(field, blocker):
    plan, attempts, judgments = trial()
    attempts[0][field] = None
    result = studio.score(plan, attempts, judgments)
    assert result["arms"]["A"]["technical_counts"]["passed"] == 18
    assert result["recommendation_blockers"] == [blocker]
    assert result["recommendation"] == "pending"


def test_missing_baseline_blocks_advice_and_limits_baseline_delta_coverage():
    config = configuration()
    config["tickets"][0]["player_baseline"] = None
    plan, attempts, judgments = trial(config)
    result = studio.score(plan, attempts, judgments)
    assert result["pairs"]["player_observed"] == 18
    assert result["pairs"]["baseline_observed"] == 15
    assert result["arms"]["B"]["player_baseline_deltas"]["delay_ms"] == -10
    assert result["recommendation_blockers"] == ["missing_player_baselines"]
    assert result["recommendation"] == "pending"


def test_time_threshold_and_baseline_rules():
    plan, attempts, judgments = trial()
    assert studio.score(plan, attempts, judgments)["recommendation"] == "retain_A"
    for slot, attempt in zip(plan["slots"], attempts):
        if slot["arm"] == "B":
            attempt["director_s"] = 4
    assert studio.score(plan, attempts, judgments)["recommendation"] == "adopt_B"
    attempts[1]["director_s"] = 4.1
    assert studio.score(plan, attempts, judgments)["recommendation"] == "retain_A"
    for judgment in judgments:
        judgment.update(A=False, B=False)
    attempts[1]["director_s"] = 4
    assert studio.score(plan, attempts, judgments)["recommendation"] == "retain_A"


def test_higher_acceptance_cannot_override_a_technical_decrease():
    plan, attempts, judgments = trial()
    attempts[1]["status"] = "failed"
    judgments[0].update(A=False, B=None, preference=None)
    judgments[1]["A"] = False
    result = studio.score(plan, attempts, judgments)
    assert result["arms"]["B"]["creative_counts"]["accepted"] > result["arms"]["A"]["creative_counts"]["accepted"]
    assert result["recommendation_blockers"] == []
    assert result["recommendation"] == "retain_A"


@pytest.mark.parametrize("check", ["assets", "policy", "review", "security"])
@pytest.mark.parametrize("index,status", [(0, "failed"), (1, "completed")])
def test_critical_failure_vetoes_otherwise_winning_recommendation(check, index, status):
    plan, attempts, judgments = trial()
    for attempt in attempts[:2]:
        attempt["checks"]["ticket"] = False
    judgments = judgments[1:]
    judgments[0]["A"] = False
    assert studio.score(plan, attempts, judgments)["recommendation"] == "adopt_B"

    attempts[index]["status"] = status
    attempts[index]["checks"][check] = False
    result = studio.score(plan, attempts, judgments)
    assert result["recommendation"] == "pending"
    assert result["recommendation_blockers"] == ["critical_check_failed"]


@pytest.mark.parametrize("index", [0, 1])
def test_recorded_spend_over_budget_vetoes_otherwise_winning_recommendation(index):
    plan, attempts, judgments = trial()
    attempts[0]["status"] = "budget"
    attempts[1]["status"] = "failed"
    attempts[index]["cost_usd"] = plan["config"]["budget_usd"]
    judgments = judgments[1:]
    judgments[0]["A"] = False
    assert studio.score(plan, attempts, judgments)["recommendation"] == "adopt_B"

    attempts[index]["cost_usd"] += 0.01
    result = studio.score(plan, attempts, judgments)
    assert result["recommendation"] == "pending"
    assert result["recommendation_blockers"] == ["recorded_spend_over_budget"]


def test_offline_controls_use_actual_results_and_block_when_failed(monkeypatch):
    results = studio.controls()
    assert len(results) >= 8
    assert all(row["passed"] and row["score"] == 1 and row["timestamp"] is None for row in results)
    actual_validator = studio.eligible_pairs

    def ignore_policy(plan, attempts):
        amended = [{**attempt, "checks": {**attempt["checks"], "policy": True}} for attempt in attempts]
        return actual_validator(plan, amended)

    monkeypatch.setattr(studio, "eligible_pairs", ignore_policy)
    observed = {row["task_id"]: row for row in studio.controls()}
    assert observed["studio-check-vetoes"]["passed"] is False
    assert observed["studio-check-vetoes"]["score"] == 0
    assert observed["studio-clean-pair"]["passed"] is True
    result = studio.score(*trial())
    assert result["offline_controls_passed"] is False
    assert result["recommendation"] == "pending"
    assert result["recommendation_blockers"] == ["offline_controls_failed"]
