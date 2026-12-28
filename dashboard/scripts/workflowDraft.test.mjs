import assert from "node:assert/strict";
import test from "node:test";
import { editWorkflowDraft, previewAuthorProposal, stageAuthorProposal } from "../src/lib/api.ts";
import { summarizeEdits } from "../src/lib/workflowDraft.ts";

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
