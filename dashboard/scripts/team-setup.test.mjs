import assert from "node:assert/strict";
import test from "node:test";
import { createOrganization, createTeam } from "../src/lib/api.ts";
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

test("an empty workflow selection stays empty and creates a team with paired empty memberships", async t => {
  assert.deepEqual(teamSelection(map, []), { workflowIds: [], roleIds: [], policyIds: [] });
  globalThis.window = { location: { pathname: "/o/default/workflow" } };
  globalThis.document = { querySelector: () => ({ getAttribute: () => "test-token" }) };
  t.after(() => {
    delete globalThis.window;
    delete globalThis.document;
  });
  let payload;
  t.mock.method(globalThis, "fetch", async (url, request) => {
    assert.equal(url, "/api/orgs/default/author/create-team");
    payload = JSON.parse(request.body);
    return Response.json({ ok: true, id: payload.id, team: payload });
  });
  const emptyTeam = { id: "later", name: "Later", role_ids: [], workflow_ids: [] };
  assert.deepEqual(await createTeam(emptyTeam), { ok: true, id: "later", team: emptyTeam });
  assert.deepEqual(payload, emptyTeam);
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

test("organization creation requests project onboarding for either starter with a checkout and returns partial success", async t => {
  const requests = [];
  const partial = { ok: true, id: "demo", onboarding: { ready: false, error: "Project setup needs attention." } };
  globalThis.window = { location: { pathname: "/o/default/workflow" } };
  globalThis.document = { querySelector: () => ({ getAttribute: () => "test-token" }) };
  t.after(() => {
    delete globalThis.window;
    delete globalThis.document;
  });
  t.mock.method(globalThis, "fetch", async (url, request) => {
    assert.equal(url, "/api/orgs/default/author/create-organization");
    const payload = JSON.parse(request.body);
    requests.push(payload);
    return Response.json(payload.onboard_project ? partial : { ok: true, id: payload.id });
  });

  const id = "demo";
  const name = "Demo";
  const target_repo = "D:/Projects/Demo";
  for (const template of ["base-software-dev", "game-dev-studio"]) {
    const input = { id, name, template, target_repo };
    assert.deepEqual(await createOrganization(input), partial);
    assert.deepEqual(requests.at(-1), { ...input, onboard_project: true });
  }
  for (const template of ["empty", "base-software-dev"]) {
    const input = { id, name, template };
    assert.deepEqual(await createOrganization(input), { ok: true, id });
    assert.deepEqual(requests.at(-1), input);
  }
});
