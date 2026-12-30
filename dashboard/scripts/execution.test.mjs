import assert from "node:assert/strict";
import test from "node:test";
import { activeManagedStep, executions, selectedExecution, sessionStatus } from "../src/lib/execution.ts";

const flow = {
  id: "make",
  steps: [
    { id: "plan", role: "role-lead" },
    { id: "build", role: "role-builder" },
    { id: "review", role: "role-lead" },
  ],
};

function session(session_id = "shared", overrides = {}) {
  return {
    session_id,
    workflow_id: flow.id,
    workflow_run_id: "shared",
    step: 1,
    role_id: "role-builder",
    completed: false,
    steps: flow.steps.map((step, index) => ({
      index, role_id: step.role, status: ["done", "current", "pending"][index],
    })),
    ...overrides,
  };
}

function managed(run_id = "shared", overrides = {}) {
  return {
    run_id,
    workflow_id: flow.id,
    status: "running",
    revision: 2,
    active_step_id: "build",
    pause_reason: null,
    pending_checks: [],
    attempts: [],
    steps: flow.steps.map((step, index) => ({
      step_id: step.id, role_id: step.role, status: ["done", "current", "pending"][index],
    })),
    ...overrides,
  };
}

function attempt(index, status, overrides = {}) {
  const step = flow.steps[index];
  return {
    step_id: step.id,
    role_id: step.role,
    attempt: 1,
    revision: 1,
    status,
    predecessor_submission_ids: [],
    submission_id: null,
    rejected_submission_id: null,
    supersedes_submission_id: null,
    provider_method: "mock",
    usage_status: "unavailable",
    ...overrides,
  };
}

test("matches exact workflow ID and the full ordered step signature for each source", () => {
  const legacy = session();
  const run = managed();
  const [first, second, third] = run.steps;
  const invalidRuns = [
    managed("unknown-workflow", { workflow_id: "Make" }),
    managed("missing-step", { steps: [first, second] }),
    managed("wrong-step-id", { steps: [first, second, {...third, step_id: "check"}] }),
    managed("wrong-role", { steps: [first, second, {...third, role_id: second.role_id}] }),
    managed("out-of-order", { steps: [third, second, first] }),
    managed(""),
  ];
  const invalidSessions = [
    session("unrelated", { workflow_id: "other" }),
    session("out-of-order", { steps: [legacy.steps[2], legacy.steps[1], legacy.steps[0]] }),
    session("wrong-role", { steps: [{...legacy.steps[0], role_id: "role-unknown"}, ...legacy.steps.slice(1)] }),
    session("short", { steps: legacy.steps.slice(0, 2) }),
    session(" "),
  ];
  assert.deepEqual(executions(flow, invalidSessions, invalidRuns), []);
  assert.deepEqual(executions({...flow, preview_only: true}, [legacy], [run]), []);
  assert.deepEqual(executions({...flow, steps: [flow.steps[0], flow.steps[0]]}, [legacy], [run]), []);
  assert.deepEqual(executions(flow, [...invalidSessions, legacy], [...invalidRuns, run]).map(item => item.key),
    ["managed:shared", "session:shared"]);
});

test("preserves matching snapshots and does not combine duplicate records or shared names", () => {
  const first = session();
  const duplicate = session("shared", { step: 2, completed: true });
  const other = session("peer");
  const run = managed("shared", { message_counts: [{ from: "plan", to: "build", kind: "answer", count: 2 }] });
  const [live, legacy, peer] = executions(flow, [first, duplicate, other], [run, managed("shared", { status: "complete" })]);
  assert.equal(live.run, run);
  assert.equal(live.session, undefined);
  assert.equal(live.label, "Running");
  assert.equal(legacy.session, first);
  assert.equal(legacy.run, undefined);
  assert.equal(legacy.current, "build");
  assert.equal(peer.session, other);
});

test("legacy position maps repeated roles by index and never indicates step acceptance", () => {
  const review = session("review", {
    role_id: "role-lead",
    step: 2,
    steps: session().steps.map((step, index) => ({ ...step, status: index === 2 ? "current" : "done" })),
  });
  const finished = session("finished", {
    completed: true,
    steps: session().steps.map(step => ({ ...step, status: "done" })),
  });
  const invalid = session("invalid", { role_id: "role-lead", step: 99 });
  const [legacy, complete, inconsistent] = executions(flow, [review, finished, invalid], []);
  assert.equal(legacy.current, "review");
  assert.deepEqual(Object.keys(legacy.steps), ["review"]);
  assert.deepEqual(legacy.steps.review, { state: "active", label: "Current", attempts: [] });
  assert.equal(complete.label, "Complete");
  assert.equal(complete.current, undefined);
  assert.deepEqual(Object.keys(complete.steps), []);
  assert.equal(inconsistent, undefined);
  assert.deepEqual(executions(flow, [session("moved", { role_id: "role-lead" })], []), []);
  // The legacy exporter reconstructs the surrounding steps from the latest definition.
  const [rebuilt] = executions(flow, [session()], []);
  assert.deepEqual(Object.keys(rebuilt.steps), ["build"]);
});

test("cancelled direct sessions retain history without projecting an active or successful step", () => {
  const ended = session("cancelled", { cancelled: true, completed: false, turns: [{ turn: 1 }] });
  const [execution] = executions(flow, [ended], []);
  assert.equal(execution.session, ended);
  assert.equal(execution.current, undefined);
  assert.deepEqual(Object.keys(execution.steps), []);
  assert.deepEqual(sessionStatus(ended), { state: "neutral", label: "Cancelled" });
  assert.deepEqual([execution.state, execution.label], ["neutral", "Cancelled"]);
  assert.equal(selectedExecution([execution], execution.key), execution);
});

test("managed attempt history uses exact step and role and retains trace order", () => {
  const accepted = attempt(0, "accepted");
  const invalidated = attempt(1, "invalidated");
  const submitted = attempt(1, "submitted", { attempt: 2, revision: 2 });
  const rejected = attempt(2, "rejected");
  const malformed = [
    attempt(2, "running", { step_id: "unknown" }),
    attempt(2, "running", { role_id: "role-builder" }),
  ];
  const [run] = executions(flow, [], [managed("managed", {
    attempts: [accepted, invalidated, rejected, submitted, ...malformed],
  })]);
  assert.equal(run.current, "build");
  assert.deepEqual(run.steps.plan, { state: "pass", label: "Accepted", attempts: [accepted] });
  assert.deepEqual(run.steps.build, { state: "wait", label: "Submitted", attempts: [invalidated, submitted] });
  assert.deepEqual(run.steps.review, { state: "fail", label: "Rejected", attempts: [rejected] });
});

test("managed run status distinguishes paused, cancelled, complete and ready", () => {
  const scenarios = [
    ["ready", "wait", "Ready", "build", "Ready"],
    ["paused", "attention", "Paused", "build", "Paused"],
    ["cancelled", "neutral", "Cancelled", "build", "Cancelled"],
    ["running", "active", "Running", "build", "Running"],
    ["completion_pending", "wait", "Completion pending", undefined, "Status unavailable"],
    ["hook_failed", "fail", "Completion hook failed", undefined, "Status unavailable"],
    ["complete", "pass", "Complete", undefined, "Status unavailable"],
  ];
  for (const [status, state, label, current, stepLabel] of scenarios) {
    const record = managed(status, { status, active_step_id: current ?? null });
    const [live] = executions(flow, [], [record]);
    assert.deepEqual([live.state, live.label, live.current, live.steps.build.label], [state, label, current, stepLabel]);
    assert.equal(live.steps.review.state, "wait");
  }
});

test("unknown active step IDs never assign focus or move history onto another step", () => {
  const invalidated = attempt(2, "invalidated");
  const [live] = executions(flow, [], [managed("managed", {
    active_step_id: "role-builder",
    attempts: [invalidated],
  })]);
  assert.equal(live.current, undefined);
  assert.equal(live.steps.build.state, "unknown");
  assert.deepEqual(live.steps.review, { state: "attention", label: "Invalidated", attempts: [invalidated] });
});

test("automatically follows a matching running managed role and keeps a selected run through completion", () => {
  const complete = managed("historic", { status: "complete", active_step_id: null });
  const ready = managed("waiting", { status: "ready" });
  const running = managed("live");
  const runs = executions(flow, [session()], [complete, ready, running]);
  const selected = selectedExecution(runs, null);
  assert.equal(selected.key, "managed:live");
  assert.equal(activeManagedStep(selected.run).role_id, "role-builder");
  assert.equal(selectedExecution(runs, "managed:historic").state, "pass");
  assert.equal(selectedExecution(runs, "definition"), undefined);
  assert.equal(selectedExecution(runs, "managed:missing"), undefined);

  const refreshed = executions(flow, [], [ready, { ...running, status: "complete", active_step_id: null }]);
  assert.equal(selectedExecution(refreshed, selected.key).state, "pass");
  assert.equal(selectedExecution(executions(flow, [session()], [complete]), null), undefined);
});
