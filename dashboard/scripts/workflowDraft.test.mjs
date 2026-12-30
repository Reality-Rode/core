import assert from "node:assert/strict";
import test from "node:test";
import { editWorkflowDraft, previewAuthorProposal, stageAuthorProposal } from "../src/lib/api.ts";
import {
  checkedWorkflowMode, managedWorkflowErrors, sessionWorkflowErrors, summarizeEdits, summarizeSessionEdits, workflowModeError,
} from "../src/lib/workflowDraft.ts";

const direction = (from, to) => ({
  from_step_id: from, to_step_id: to, max_rounds: 2, max_body_bytes: 256, kinds: ["question"],
});
const base = {
  steps: ["plan", "review"].map(step_id => ({step_id, role_id: "role-lead", attempt_limit: 2})),
  communication: { default: "deny", edges: [direction("plan", "review"), direction("review", "plan")] },
  budgets: { max_rejection_events: 4 },
};

test("visual review compares ordered steps, independent grant directions and limits", () => {
  const edited = structuredClone(base);
  edited.steps.reverse();
  edited.steps[0].attempt_limit = 3;
  edited.communication.edges.shift();
  edited.communication.edges[0].kinds.push("feedback");
  edited.budgets.max_rejection_events = 0;
  assert.deepEqual(summarizeEdits(base, structuredClone(base)), []);
  assert.deepEqual(summarizeEdits(base, edited), [
    "Handoffs · review → plan",
    "review · attempts · 2 → 3",
    "Revoked · plan → review",
    "review → plan · question · 2 rounds · 256 bytes → question, feedback · 2 rounds · 256 bytes",
    "max rejection events · 4 → 0",
  ]);
});

test("workflow editing uses the selected organization and stages only on explicit request", async t => {
  globalThis.window = { location: { pathname: "/o/sample/studio" } };
  globalThis.document = { querySelector: () => ({getAttribute: () => "test-only"}) };
  t.after(() => { delete globalThis.window; delete globalThis.document; });
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ ok: true }));
  const payload = { kind: "workflow", target_id: "custom", artifact_markdown: "draft", target_relpath: "nested/custom.md" };
  await editWorkflowDraft("custom", "original", base);
  await previewAuthorProposal(payload);
  assert.equal(fetch.mock.callCount(), 2);
  await stageAuthorProposal(payload);
  assert.deepEqual(fetch.mock.calls.map(call => call.arguments[0]), [
    "/api/orgs/sample/author/workflow-draft", "/api/orgs/sample/author/preview", "/api/orgs/sample/author/stage",
  ]);
  const [apply, preview, stage] = fetch.mock.calls.map(call => call.arguments[1]);
  assert.equal(apply.method, "POST");
  assert.equal(apply.headers.Authorization, "Bearer test-only");
  assert.deepEqual(JSON.parse(apply.body), {target_id: "custom", artifact_markdown: "original", draft: base});
  assert.deepEqual(JSON.parse(preview.body), payload);
  assert.deepEqual(JSON.parse(stage.body), payload);
});

test("local session role order is required, scoped, and allows repeated roles", () => {
  const roles = ["role-plan", "role-review"];
  assert.deepEqual(sessionWorkflowErrors({steps: []}, roles), ["Add at least one role to the session order."]);
  assert.deepEqual(sessionWorkflowErrors({steps: ["role-plan", "", "role-other"]}, roles), [
    "Step 2: choose an active role.", "Step 3: choose an active role.",
  ]);
  assert.deepEqual(sessionWorkflowErrors({steps: ["role-plan", "role-review", "role-plan"]}, roles), []);
  assert.deepEqual(summarizeSessionEdits({steps: ["role-review", "role-plan"]}, {steps: roles}), [
    "Session order · role-plan → role-review",
  ]);
});

test("managed editor checks require concrete roles, output contracts, channel limits and retry budgets", () => {
  const draft = structuredClone(base);
  draft.steps.forEach(step => {
    step.output_contract = "verified-output";
    step.required_policy_ids = ["policy-auth"];
  });
  Object.assign(draft.budgets, { max_corrective_retries_per_edge: 0, max_transport_retries: 2 });
  const roles = ["role-lead"];
  const policies = ["policy-auth"];
  assert.deepEqual(managedWorkflowErrors(draft, roles, policies), []);
  Object.assign(draft.steps[1], { role_id: "", output_contract: "  ", attempt_limit: 0, required_policy_ids: ["policy-other"] });
  draft.communication.edges[0].kinds = [];
  draft.communication.edges[1].max_rounds = 1.5;
  draft.budgets.max_transport_retries = -1;
  delete draft.budgets.max_rejection_events;
  assert.deepEqual(managedWorkflowErrors(draft, roles, policies), [
    "Step 2: enter an active role, an output contract, a positive whole number of attempts, available policies.",
    "plan → review: select message types and enter positive whole numbers for rounds and bytes, or remove the grant.",
    "review → plan: select message types and enter positive whole numbers for rounds and bytes, or remove the grant.",
    "Total rejections: enter zero or a positive whole number.",
    "Transport retries: enter zero or a positive whole number.",
  ]);
});

test("a workflow preview uses the runtime mode even when the ID ends in local", () => {
  const workflow = { workflow_id: "example-local", legacy: false };
  assert.equal(checkedWorkflowMode(workflow), "managed");
  assert.equal(checkedWorkflowMode({ legacy: true }), "session");
  assert.equal(checkedWorkflowMode(), undefined);
  assert.match(workflowModeError("session", workflow), /match the selected execution mode/);
  assert.match(workflowModeError("managed"), /managed workflow/);
  assert.equal(workflowModeError("managed", workflow), undefined);
  assert.equal(workflowModeError("session", { legacy: true }), undefined);
});

test("session editing sends the role list through the scoped draft endpoint", async t => {
  globalThis.window = { location: { pathname: "/o/sample/studio" } };
  globalThis.document = { querySelector: () => ({getAttribute: () => "test-only"}) };
  t.after(() => { delete globalThis.window; delete globalThis.document; });
  const draft = { steps: ["role-plan", "role-review", "role-plan"] };
  const result = { mode: "session", draft, roles: ["role-plan", "role-review"], policies: [], artifact_markdown: "draft" };
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json(result));
  assert.deepEqual(await editWorkflowDraft("sample-local", "original", draft), result);
  assert.deepEqual(JSON.parse(fetch.mock.calls[0].arguments[1].body), {
    target_id: "sample-local", artifact_markdown: "original", draft,
  });
});

test("workflow preview and staging carry creation intent and the selected team", async t => {
  globalThis.window = { location: { pathname: "/o/sample/studio" } };
  globalThis.document = { querySelector: () => ({getAttribute: () => "test-only"}) };
  t.after(() => { delete globalThis.window; delete globalThis.document; });
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ ok: true }));
  const proposal = { kind: "workflow", target_id: "sample-local", artifact_markdown: "draft", create_workflow: true };
  await previewAuthorProposal(proposal);
  assert.equal(fetch.mock.callCount(), 1);
  const teamProposal = { ...proposal, workflow_team_id: "archive" };
  await previewAuthorProposal(teamProposal);
  await stageAuthorProposal(teamProposal);
  assert.deepEqual(fetch.mock.calls.map(call => [call.arguments[0], JSON.parse(call.arguments[1].body)]), [
    ["/api/orgs/sample/author/preview", proposal],
    ["/api/orgs/sample/author/preview", teamProposal],
    ["/api/orgs/sample/author/stage", teamProposal],
  ]);
});
