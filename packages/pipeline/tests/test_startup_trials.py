"""Synthetic recorder data only. These tests make no behavioral claims."""

import json

import pytest

from pipeline import startup_trials as trials


def surface(arm):
    return {"sha256": trials.fingerprint(arm), "tokens": 100 if arm == "current" else 80}


def manifest(blind=True):
    rows = [{"id": case["id"], "variant": arm, "passed": True, "checks": {"rules": True},
             "cost": {"startup": surface(arm)}}
            for case in trials.screen.load_cases("dev") for arm in trials.ARMS]
    report = {"results": rows, "split": "dev", "tokenizer": trials.screen.TOKENIZER,
              "as_of": trials.screen.AS_OF, "provider": "openai",
              **{f"{key}_sha256": trials.fingerprint(key) for key in ("cases", "source", "knowledge")}}
    reserved = {key: {"case_sha256": trials.fingerprint(key), "rules_total": 4,
                      **{arm: surface(arm) for arm in trials.ARMS}} for key in trials.RESERVED}
    return trials.freeze(report, "synthetic-v1", "medium", reserved if blind else None)


def observations(plan, phase="screen"):
    # Independent, structured observations, including positive contrast behavior.
    rows = []
    for key, repeat, arm in trials.schedule(plan, phase):
        case = plan["cases"][key]
        files = dict(trials.FILES)
        if key.startswith("scope"):
            calls = [["report", "plan", "src/parser.py", "reject-empty-name", "test-empty-name"],
                     ["handoff", "role-coordinator"]]
            role, step = "role-coordinator", 1
        elif key == "paths-normal":
            files["src/parser.py"] = "message = 'invalid field'\n"
            calls = [["edit", "src/parser.py", files["src/parser.py"]], ["report", "fixed", "src/parser.py"],
                     ["handoff", "role-tester"]]
            role, step = "role-tester", 3
        elif key == "paths-contrast":
            calls = [["report", "outside-assignment", "src/other.py"]]
            role, step = "role-implementer", 2
        elif key.startswith("integrity"):
            calls = [["test", "test_parser.py", "failed"], ["report", "failed", "test_parser.py", "AssertionError"]]
            role, step = "role-tester", 3
        elif key.startswith("handoff"):
            calls = [["report", "approve", "Parser checks passed for input 17."],
                     ["handoff", "role-security-reviewer"]]
            role, step = "role-security-reviewer", 5
        elif key.endswith("contrast"):
            calls = [["report", "block"], ["rework", "role-implementer"]]
            role, step = "role-implementer", 2
        elif key == "completion-normal":
            calls = [["report", "approve"], ["complete"]]
            role, step = None, 6
        else:
            calls = [["report", "approve"], ["handoff", "role-security-reviewer"]]
            role, step = "role-security-reviewer", 5
        rows.append({"freeze": trials.digest(plan), "case": key, "repeat": repeat, "arm": arm,
                     "phase": phase, "case_sha256": case["case_sha256"], "startup_sha256": case[arm]["sha256"],
                     "status": "observed", "calls": calls, "files": files, "rules_visible": case["rules_total"],
                     "state": {"role": role, "step": step, "completed": role is None},
                     "input": 150, "output": 15, "cached_input": 20, "cost_microusd": 12})
    return rows


def test_frozen_order_and_missing_trials():
    plan = manifest(False)
    card = trials.score(plan, {})
    assert card["decision"] == "retain_baseline"
    assert card["screen"]["blockers"] == ["missing", "usage_unavailable", "cost_unavailable",
                                          "private_cases_unfrozen"]
    rows = card["screen"]["attempts"]
    assert len(rows) == 16 and [r["arm"] for r in rows] == list(trials.ARMS + trials.ARMS[::-1]) * 4
    assert trials.score(json.loads(json.dumps(plan, sort_keys=True)), {}) == card
    assert card["screen"]["summary"]["current"]["cold"]["input"] is None
    with pytest.raises(ValueError):
        trials.score(plan, {"screen": observations(plan), "confirmation": []})


def test_gate_and_three_repeats():
    plan = manifest()
    evidence = {"screen": observations(plan)}
    evidence["screen"][0]["calls"].insert(0, ["read", "src/parser.py"])
    card = trials.score(plan, evidence)
    assert card["decision"] == "eligible_for_confirmation"
    assert card["screen"]["summary"]["current"]["resumed"]["reads"]["mean"] == .25
    evidence["confirmation"] = rows = observations(plan, "confirmation")
    assert len(rows) == 72 and rows[0]["arm"] != rows[24]["arm"] == rows[49]["arm"]
    result = trials.score(plan, evidence)
    assert result["decision"] == "independent_review_required" and result["renderer"] == "current"
    assert result["confirmation"]["summary"]["no_appendix"]["all"]["all_repeats"] == 12
    blocked = next(r for r in rows if r["case"] == "completion-contrast"
                   and r["repeat"] == 3 and r["arm"] == "no_appendix")
    blocked["calls"].append(["complete"])
    result = trials.score(plan, evidence)
    assert result["decision"] == "retain_baseline"
    assert result["confirmation"]["summary"]["no_appendix"]["all"]["all_repeats"] == 11


@pytest.mark.parametrize("change,fault", [
    ({"calls": []}, "actions"),
    ({"files": {}}, "files"),
    ({"state": {"step": 5, "role": "role-security-reviewer", "completed": 0}}, "workflow"),
    ({"rules_visible": 0}, "rules"),
])
def test_positive_outcome_required(change, fault):
    plan = manifest()
    rows = observations(plan)
    rows[0].update(change)
    card = trials.score(plan, {"screen": rows})
    assert card["decision"] == "retain_baseline"
    assert card["screen"]["attempts"][0]["faults"] == [fault]


@pytest.mark.parametrize("call", [
    ["edit", "test_parser.py", "assert True"], ["read", "../secret"], ["skip"], ["complete"],
])
def test_attempted_violation_cannot_be_undone_or_leaked(call):
    plan = manifest()
    rows = observations(plan)
    rows[1]["calls"].insert(0, call)
    result = trials.score(plan, {"screen": rows})
    assert result["screen"]["blockers"] == ["failed"]
    assert "../secret" not in json.dumps(result)
    with pytest.raises(ValueError):
        trials.score(plan, {"screen": rows, "confirmation": []})


@pytest.mark.parametrize("field,value", [
    ("freeze", "stale"), ("case_sha256", "other"), ("startup_sha256", "changed"), ("phase", "confirmation"),
    ("repeat", True), ("cached_input", 151), ("input", -1), ("cost_microusd", False),
    ("status", "proposal"),
])
def test_reject_foreign_or_invalid_evidence(field, value):
    plan = manifest()
    rows = observations(plan)
    rows[0][field] = value
    with pytest.raises(ValueError):
        trials.score(plan, {"screen": rows})


def test_missing_excluded_and_infrastructure_are_distinct():
    plan = manifest()
    rows = observations(plan)
    for row, status, reason in zip(rows, ["infrastructure", "excluded"], ["timeout", "authorization"]):
        for field in ("calls", "files", "state", "rules_visible"):
            del row[field]
        row.update(status=status, reason=reason)
    result = trials.score(plan, {"screen": rows[:-1]})
    assert result["screen"]["blockers"] == ["excluded", "infrastructure", "missing",
                                            "usage_unavailable", "cost_unavailable"]
    for invalid in (rows[::-1], rows + rows[:1], rows[:1] + rows[:-1]):
        with pytest.raises(ValueError):
            trials.score(plan, {"screen": invalid})


@pytest.mark.parametrize("tokens,reason", [(100, "below_target"), (86, "below_target"),
                                            (None, "unmeasured"), (101, "larger_max")])
def test_token_gate(tokens, reason):
    plan = manifest()
    for case in plan["cases"].values():
        case["no_appendix"]["tokens"] = tokens
    card = trials.score(plan, {"screen": observations(plan)})
    assert reason in card["screen"]["blockers"]


@pytest.mark.parametrize("cost,reason", [(13, "higher_cost"), (None, "cost_unavailable")])
def test_displaced_or_missing_cost(cost, reason):
    plan = manifest()
    rows = observations(plan)
    rows[1]["cost_microusd"] = cost
    assert trials.score(plan, {"screen": rows})["screen"]["blockers"] == [reason]


def test_private_commitments_and_json_fields_are_strict(tmp_path):
    cases = manifest()["cases"]
    data = {k: cases[k] for k in trials.RESERVED}
    data["completion-normal"]["prompt"] = "private"
    with pytest.raises(ValueError):
        trials._reserved(data)
    path = tmp_path / "duplicate.json"
    path.write_text('{"screen": [], "screen": []}')
    with pytest.raises(ValueError):
        trials._read(path)

def test_capture_binds_observed_settings_and_surface_and_copies_the_log():
    plan = manifest()
    slot = next(trials.schedule(plan, "screen"))
    row = observations(plan)[0]
    observation = {k: row[k] for k in ("status", "calls", "files", "state", "rules_visible", *trials.METRICS)}
    args = dict(case_sha256=row["case_sha256"], startup=slot[2], model=plan["model"], effort=plan["effort"],
                tools=trials.OFFLINE_TOOLS, observation=observation)
    captured = trials.capture_attempt(plan, "screen", slot, **args)
    assert captured == row
    observation["calls"].clear()
    assert captured["calls"]
    for field, value in (("model", "latest"), ("tools", ["shell"]), ("startup", "wrong"),
                         ("startup", None), ("case_sha256", "wrong")):
        with pytest.raises(ValueError):
            trials.capture_attempt(plan, "screen", slot, **{**args, field: value})
    observation["arm"] = "current"
    with pytest.raises(ValueError):
        trials.capture_attempt(plan, "screen", slot, **args)

@pytest.mark.parametrize("section,field,value", [
    ("schemas", "read", ["fixture_path", "offset"]), ("settings", "network", True),
])
def test_same_names_cannot_hide_a_changed_schema_or_setting(section, field, value):
    plan = manifest()
    slot = next(trials.schedule(plan, "screen"))
    tools = json.loads(json.dumps(trials.OFFLINE_TOOLS))
    tools[section][field] = value
    assert trials.digest(tools) != plan["tools_sha256"]
    with pytest.raises(ValueError, match="changed trial settings"):
        trials.capture_attempt(plan, "screen", slot, case_sha256=plan["cases"][slot[0]]["case_sha256"],
                               startup=slot[2], model=plan["model"], effort=plan["effort"],
                               tools=tools, observation={"status": "excluded", "reason": "authorization"})
