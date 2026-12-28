import { deepEqual, equal } from "node:assert/strict";
import { test } from "node:test";
import { scopedDefinitions, studioDraftDefaults, unassignedRoles } from "../src/lib/studioScope.ts";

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
