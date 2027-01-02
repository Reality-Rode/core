import assert from "node:assert/strict";
import test from "node:test";
import {
  canStartWorkflowPreview, plannerSelection, requestWorkflowPreview, workflowPlannerError,
} from "../src/lib/workflowPlanner.ts";

const local = {
  id: "animal-design",
  name: "Animal Design",
  communication: null,
  steps: [
    { id: "lead", role: "role-producer", policies: ["policy-review-gate"], output: "Research brief" },
    { id: "research", role: "role-researcher", policies: [], output: "Research report" },
  ],
};
const managed = { ...local, id: "animal-design-v2", communication: [] };
const map = { workflows: [local, managed] };
const catalog = map.workflows.map(flow => ({ id: flow.id, steps: flow.steps.map(step => step.role) }));
const team = { id: "creative", workflow_ids: [local.id, managed.id] };
const teams = [team];
const select = id => plannerSelection(id, catalog, map, teams, team.id);
const task = "  Review the research brief  ";
const managedPreview = { workflow_id: managed.id, team_id: team.id, workflow: { legacy: false } };

function managedEndpoint(hasCredential, calls, preview = managedPreview) {
  return async payload => {
    calls.push(payload);
    if (!hasCredential) throw new Error("REFUSE_OPERATOR: an active local operator credential is required");
    return preview;
  };
}

test("team-local preview shows the published order without a managed request in either operator state", async () => {
  const calls = [];
  for (const hasCredential of [false, true]) {
    const result = await requestWorkflowPreview(select(local.id), task, team.id, managedEndpoint(hasCredential, calls));
    assert.deepEqual(result, { mode: "local", flow: local });
    assert.equal(result.flow.steps[0].role, "role-producer");
    assert.deepEqual(result.flow.steps[0].policies, ["policy-review-gate"]);
    assert.equal(canStartWorkflowPreview(result), false);
  }
  assert.deepEqual(calls, []);
});

test("managed preview forwards the explicit workflow and team and requires operator authorization", async () => {
  const calls = [];
  const selection = select(managed.id);
  await assert.rejects(requestWorkflowPreview(selection, task, team.id, managedEndpoint(false, calls)), err => {
    assert.match(workflowPlannerError(err), /^REFUSE_OPERATOR.*authorized operator.*local Studio server/);
    return true;
  });
  const result = await requestWorkflowPreview(selection, task, team.id, managedEndpoint(true, calls));
  assert.deepEqual(result, { mode: "remote", preview: managedPreview });
  assert.equal(canStartWorkflowPreview(result), true);
  const expected = { task: task.trim(), workflow_id: managed.id, team_id: team.id };
  assert.deepEqual(calls, [expected, expected]);
});

test("missing, stale and preview-only definitions never fall back to managed preview", async () => {
  const calls = [];
  const mismatched = [{ id: local.id, steps: ["role-researcher", "role-producer"] }];
  const invalid = [
    select("obsolete"),
    plannerSelection(local.id, catalog, undefined, teams, team.id),
    plannerSelection(local.id, mismatched, map, teams, team.id),
    plannerSelection(local.id, catalog, { workflows: [local, local] }, teams, team.id),
    plannerSelection(local.id, catalog, { workflows: [{ ...local, communication: undefined }] }, teams, team.id),
    plannerSelection(local.id, catalog, { workflows: [{ ...local, preview_only: true }] }, teams, team.id),
    plannerSelection(local.id, catalog, map, [{ ...team, workflow_ids: [] }], team.id),
    plannerSelection(local.id, catalog, map, teams, "other"),
  ];
  for (const selection of invalid) {
    assert.equal(selection.mode, "unavailable");
    await assert.rejects(requestWorkflowPreview(selection, task, team.id, managedEndpoint(true, calls)), /unavailable/);
  }
  assert.deepEqual(calls, []);
});

test("All teams requires choosing a team for a published local workflow with team ownership", async () => {
  const calls = [];
  const moreTeams = [...teams, { id: "other", workflow_ids: [local.id] }];
  for (const scope of [teams, moreTeams]) {
    const selection = plannerSelection(local.id, catalog, map, scope);
    await assert.rejects(requestWorkflowPreview(selection, task, undefined, managedEndpoint(true, calls)), /Choose the intended team/);
  }
  const standalone = plannerSelection(local.id, catalog, map, []);
  assert.equal((await requestWorkflowPreview(standalone, task, undefined, managedEndpoint(true, calls))).mode, "local");
  assert.deepEqual(calls, []);
});

test("organization-wide task discovery is preserved and a returned legacy plan cannot start", async () => {
  const calls = [];
  const legacyPreview = { workflow_id: local.id, workflow: { legacy: true } };
  const result = await requestWorkflowPreview(plannerSelection("", catalog, map, teams), task, undefined,
    managedEndpoint(true, calls, legacyPreview));
  assert.deepEqual(calls, [{ task: task.trim() }]);
  assert.equal(canStartWorkflowPreview(result), false);
  await assert.rejects(requestWorkflowPreview(select(managed.id), task, team.id,
    managedEndpoint(true, calls, legacyPreview)), /differs from the selected definition/);
  await assert.rejects(requestWorkflowPreview(select(managed.id), task, team.id,
    managedEndpoint(true, calls, { ...legacyPreview, workflow_id: managed.id })), /differs from the selected definition/);
  await assert.rejects(requestWorkflowPreview(select(managed.id), task, team.id,
    managedEndpoint(true, calls, { ...managedPreview, team_id: "unexpected-team" })), /differs from the selected definition or team/);
  assert.match(workflowPlannerError(new Error("REFUSE_TEAM")), /intended installed team/);
  assert.match(workflowPlannerError(new Error("REFUSE_ROLLOUT")), /organization and repository/);
});
