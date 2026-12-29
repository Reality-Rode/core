import { deepEqual, equal } from "node:assert/strict";
import { test } from "node:test";
import { scopedDefinitions, studioDraftDefaults, unassignedRoles } from "../src/lib/studioScope.ts";
import { canReviewDocuments, documentScope, hasDocumentApproval, matchesDocumentScope, matchingDocumentApprovals } from "../src/lib/workflowDocuments.ts";

const definitions = (...ids) => ids.map((id) => ({ id }));

test("Studio retains organization rows and filters team membership, including an empty team", () => {
  const organization = definitions("first", "second");
  equal(scopedDefinitions(organization), organization);
  deepEqual(scopedDefinitions(organization, definitions("second", "unavailable")), definitions("second"));
  deepEqual(scopedDefinitions(organization, []), []);
});

test("an empty organization has no placeholder dependencies or mock starter options", () => {
  deepEqual(studioDraftDefaults([], []), {
    requiredIds: [], steps: [], workflowPolicyIds: [], mockRoleAvailable: false, mockWorkflowAvailable: false,
  });
});

test("a custom team starts a workflow with an available role and the role's output", () => {
  const roles = [{ id: "role-custom", output: "Custom output: report" }];
  const defaults = studioDraftDefaults(roles, definitions("policy-custom"), { roles });
  deepEqual(defaults.steps, [{ step: "work", role: "role-custom", contract: "Custom output: report" }]);
  deepEqual(defaults.requiredIds, []);
  deepEqual(defaults.workflowPolicyIds, []);
  equal(defaults.mockWorkflowAvailable, false);
});

test("the complete starter still uses its existing workflow and required policies", () => {
  const defaults = studioDraftDefaults(
    definitions("role-planner", "role-implementer", "role-reviewer"),
    definitions("policy-auth", "policy-secrets"),
  );
  deepEqual(defaults.steps.map(({ step }) => step), ["plan", "implement", "review"]);
  deepEqual(defaults.requiredIds, ["policy-auth", "policy-secrets"]);
  deepEqual(defaults.workflowPolicyIds, ["policy-auth"]);
  equal(defaults.mockRoleAvailable, true);
  equal(defaults.mockWorkflowAvailable, true);
});

test("new active roles can be assigned without listing another team's members", () => {
  const teams = [{ role_ids: ["ours"] }, { role_ids: ["theirs"] }];
  deepEqual(unassignedRoles(definitions("ours", "new", "theirs"), teams), definitions("new"));
});

test("document reviews allow handoffs alone and preserve explicit revision and file names", () => {
  deepEqual(documentScope("  run-1 ", " worker ", "docs/A B.md\r\n \t\r\n design.md\ndesign.md\nnotes.md ", " design-v2 ", "45", false), {
    id: "run-1", worker_id: "worker", paths: ["docs/A B.md", " design.md", "design.md", "notes.md "],
    revision: "design-v2", minutes: 45, accept_handoffs: false,
  });
  equal(canReviewDocuments(documentScope("run-1", "", "", "", "15", true)), true);
  equal(canReviewDocuments(documentScope("run-1", "", "", "", "15", false)), false);
  equal(canReviewDocuments(documentScope("run-1", "", "docs/design.md", "", "61", false)), false);
  equal(canReviewDocuments(documentScope("run-1", "", "docs/design.md", "", "1.5", false)), false);
  equal(canReviewDocuments(documentScope("", "", "docs/design.md", "", "10", false)), false);
});

test("document approval controls require a response for the chosen run, worker, and team", () => {
  const review = { run_id: "run-1", agent_id: "worker", team_id: "team-a" };
  equal(matchesDocumentScope(review, { id: "run-1", worker_id: "worker" }, "team-a"), true);
  equal(matchesDocumentScope(review, { id: "run-1" }), true);
  equal(matchesDocumentScope(review, { id: "run-1" }, "team-b"), false);
  equal(matchesDocumentScope(review, { id: "run-1", worker_id: "other" }, "team-a"), false);
  equal(matchesDocumentScope(review, { id: "run-2" }, "team-a"), false);
});

test("expired stored approvals still support revocation", () => {
  equal(hasDocumentApproval({ approved: false, expires_at: "2026-12-29T12:00:00Z" }), true);
  equal(hasDocumentApproval({ approved: false }), false);
});

test("stored approvals keep prior attempts but exclude other runs, workers, and teams", () => {
  const first = { run_id: "run-1", agent_id: "worker", team_id: "team-a", step_id: "plan", attempt: 1,
    version: "first", approved: false, expires_at: "2026-12-29T12:00:00Z" };
  const second = { ...first, version: "second", step_id: "build", attempt: 2, approved: true };
  const entries = [first, second, { ...first, agent_id: "other" }, { ...first, team_id: "team-b" },
    { ...first, run_id: "run-2" }, { ...first, expires_at: undefined }];
  deepEqual(matchingDocumentApprovals(entries, { id: "run-1", worker_id: "worker" }, "team-a"), [first, second]);
});
