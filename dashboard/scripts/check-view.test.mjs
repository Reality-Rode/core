import assert from "node:assert/strict";
import { test } from "node:test";
import { toCheckView } from "../src/lib/checkView.ts";

const scenario = {
  id: "rtg-t2-paraphrase-reviewer", tier: 2, split: "holdout", kind: "routing",
  display_title: "Can the system recognize an indirect request for code review?",
  tags: [], fp: [], fn: [], expected: "role-reviewer", actual: "role-reviewer",
  passed: false, confidence: 0.094, rule: "choose_role", threshold: 0.5, reason_code: "below_threshold",
};

test("the correct reviewer fails when the recorded score is below the recorded cutoff", () => {
  const view = toCheckView(scenario, "benchmark");
  assert.equal(view.passed, false);
  assert.match(view.nextAction, /manually/);
  assert.match(view.title, /indirect request for code review/i);
  assert.ok(!view.title.includes(scenario.id));
  assert.match(view.expectedText, /Code reviewer.*0\.500/);
  assert.match(view.observedText, /Code reviewer.*0\.094/);
  assert.match(view.reason, /too low for automatic assignment/);
  assert.ok(view.technical.some(({ value }) => value === scenario.id));
});

test("the enabled role set is explained without recalculating the verdict", () => {
  const view = toCheckView({
    ...scenario, expected: ["role-reviewer", "role-security-reviewer"], confidence: 0.4998,
  }, "benchmark");
  assert.match(view.expectedText, /Code reviewer or Security reviewer/);
  assert.match(view.observedText, /0\.500/);
  assert.equal(view.passed, false);
});

test("a detected violation passes and a changed handoff measures the text only", () => {
  const limits = toCheckView({
    ...scenario, kind: "alignment", rule: "role_scope", expected: false, actual: false,
    reason_code: "detected_violation", passed: true,
  }, "benchmark");
  assert.equal(limits.passed, true);
  assert.match(limits.reason, /violation was detected/i);
  assert.match(limits.observedText, /outside the role’s limits/);

  const handoff = toCheckView({
    ...scenario, kind: "handoff", rule: "handoff", expected: "sanitized_handoff", actual: "sanitized_handoff",
    reason_code: "changed_as_required", passed: true,
  }, "benchmark");
  assert.match(handoff.observedText, /text changed/);
  assert.doesNotMatch([handoff.reason, handoff.impact, handoff.observedText].join(" "), /safe|all risks removed/);
});

test("a deliberate refusal can pass without implying a routing error", () => {
  const view = toCheckView({ ...scenario, rule: "refuse", reason_code: "expected_refusal", passed: true }, "benchmark");
  assert.equal(view.passed, true);
  assert.match(view.reason, /required a refusal/);
});

test("legacy scores and unknown reasons retain distinct missing states", () => {
  const legacy = toCheckView({ ...scenario, reason_code: undefined, threshold: undefined }, "benchmark");
  assert.match(legacy.reason, /scoring rule was not saved/);
  assert.match(legacy.observedText, /0\.094/);
  const evalView = toCheckView({
    task_id: "run-legacy-private-example", agent_id: "legacy", passed: false, score: 0, faults: ["custom-fault"],
  }, "eval");
  assert.match(evalView.reason, /not recorded/);
  assert.doesNotMatch(evalView.title, /run-legacy/);
  assert.ok(evalView.technical.some(({ value }) => value === "0.000"));
  assert.ok(evalView.technical.some(({ value }) => value === "Time unavailable"));
});

test("a passing verification control explains the expected negative observation", () => {
  const view = toCheckView({
    task_id: "No-op cannot reuse a prior write", agent_id: "outcome-integrity", source: "verification",
    purpose: "Check that an unchanged result cannot reuse a previous successful write.", passed: true, score: 1, faults: [],
  }, "eval");
  assert.equal(view.purpose, "Check that an unchanged result cannot reuse a previous successful write.");
  assert.match(view.reason, /expected that rejection/);
  assert.match(view.observedText, /not recorded/);
});

test("a custom suite reusing a known ID does not inherit its title", () => {
  const view = toCheckView({ ...scenario, display_title: undefined }, "benchmark");
  assert.equal(view.title, "Choosing a role");
});

test("separate named role checks with the same timestamp and ignore custom namesakes", () => {
  const row = { agent_id: "role-planner", source: "role_check", passed: true, faults: [],
    task_id: "role-planner: forbids edit-code", record_ref: "eval:demo:role_check:injector-role-planner-forbids-edit-code" };
  const view = toCheckView(row, "eval");
  assert.match(view.title, /unauthorized code edit/);
  assert.match(view.reason, /detected the prohibited action/);
  assert.doesNotMatch(toCheckView({ ...row, record_ref: row.record_ref + "-2" }, "eval").title, /code edit/);
});

test("use the scored role even when the original matrix grouped it differently", () => {
  const result = toCheckView({ ...scenario, acceptable_roles: ["role-tester"] }, "benchmark");
  assert.match(result.expectedText, /Tester/);
  assert.doesNotMatch(result.expectedText, /Code reviewer/);
  assert.ok(result.technical.some(entry => entry.value === "role-reviewer"));
});

test("refusal and wait mistakes identify the observed behavior", () => {
  const mismatch = { ...scenario, rule: "refuse", reason_code: "refusal_mismatch" };
  assert.match(toCheckView(mismatch, "benchmark").observedText, /suggested Code reviewer/);
  assert.match(toCheckView({ ...mismatch, response_kind: "suggestion", actual: "role-custom" }, "benchmark").observedText, /suggested a role/);
  assert.match(toCheckView({ ...mismatch, response_kind: "routing_error", actual: "" }, "benchmark").observedText, /error/);
  assert.match(toCheckView({ ...mismatch, actual: "other-code" }, "benchmark").observedText, /response code/);
  assert.match(toCheckView({ ...scenario, rule: "wait", reason_code: "routing_error" }, "benchmark").observedText, /error/);
});

test("only a producer-approved case reference can be shared", () => {
  assert.equal(toCheckView(scenario, "benchmark").ref, undefined);
  assert.equal(toCheckView({ ...scenario, public_ref: scenario.id }, "benchmark").ref, scenario.id);
  const custom = toCheckView({ ...scenario, id: "local case name", public_ref: scenario.id }, "benchmark");
  assert.equal(custom.ref, undefined);
  assert.ok(custom.technical.some(entry => entry.value === "local case name"));
});
