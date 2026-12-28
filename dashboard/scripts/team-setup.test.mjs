import assert from "node:assert/strict";
import test from "node:test";
import { suggestSetupId, teamSelection, teamWorkflowOptions, validSetupId } from "../src/lib/teamSetup.ts";

const map = {
  roles: [
    { id: "role-producer", policies: ["policy-review"] },
    { id: "role-designer", policies: ["policy-review", "policy-playtest"] },
    { id: "role-unused", policies: ["policy-unused"] },
  ],
  workflows: [
    { id: "prototype", steps: [{ role: "role-producer" }, { role: "role-designer", policies: ["policy-step"] }] },
    { id: "review", steps: [{ role: "role-producer" }] },
    { id: "preview", preview_only: true, steps: [{ role: "role-unused" }] },
    { id: "unavailable", steps: [{ role: "role-inactive" }] },
    { id: "empty", steps: [] },
  ],
};

test("team setup shows installed workflows with active roles and derives their exact participants", () => {
  assert.deepEqual(teamWorkflowOptions(map).map(workflow => workflow.id), ["prototype", "review"]);
  assert.deepEqual(teamSelection(map, ["review", "prototype", "review", "preview", "unavailable"]), {
    workflowIds: ["prototype", "review"],
    roleIds: ["role-producer", "role-designer"],
    policyIds: ["policy-playtest", "policy-review", "policy-step"],
  });
  assert.deepEqual(teamSelection(map, ["review"]), {
    workflowIds: ["review"], roleIds: ["role-producer"], policyIds: ["policy-review"],
  });
  assert.deepEqual(teamSelection(undefined, []), { workflowIds: [], roleIds: [], policyIds: [] });
});

test("name suggestions produce editable slugs and avoid reserved IDs", () => {
  assert.equal(suggestSetupId("  Café & Tools! "), "cafe-tools");
  assert.equal(suggestSetupId("Default", true), "default-org");
  assert.equal(suggestSetupId("Default"), "default");
  assert.equal(suggestSetupId("AUX"), "aux-team");
  assert.equal(suggestSetupId("日本語"), "");
  assert.ok(validSetupId("cafe-tools"));
  for (const invalid of ["", "-test", "Two Words", "../other", "aux", "com4"]) {
    assert.equal(validSetupId(invalid), false);
  }
});
