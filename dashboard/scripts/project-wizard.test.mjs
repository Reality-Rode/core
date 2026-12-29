import assert from "node:assert/strict";
import test from "node:test";
import { randomUUID } from "node:crypto";
import { studioJobs } from "../server/studioJobs.ts";
import { childFolder, hasManagedPlanReview, planRequest, projectPath } from "../src/lib/projectWizard.ts";

test("the project goes into a new child of the selected parent", () => {
  assert.equal(projectPath("D:\\", "garden"), "D:\\garden");
  assert.equal(projectPath("D:\\Test Projects\\", "garden"), "D:\\Test Projects\\garden");
  assert.equal(projectPath("D:/Projects/", "garden"), "D:/Projects/garden");
  assert.equal(projectPath("/", "garden"), "/garden");
  assert.equal(childFolder("D:\\", "Test Projects"), "D:\\Test Projects");
  for (const path of ["", "D:relative", "../garden", "//network/share", "\\\\host\\share", "D:\\..\\docs", "D:/.git"]) {
    assert.equal(projectPath(path, "garden"), "");
  }
  for (const name of ["", "garden/a", "../a", ".git"]) assert.equal(projectPath("D:/", name), "");
});

test("use only a current model and send no local project metadata", () => {
  assert.deepEqual(planRequest("  Design a review team  ", {provider:"codex-local", model:"gpt-6", choice:"new", revision:"first"}), {
    description: "Design a review team", provider: "codex-local", model: "gpt-6", choice: "new", revision: "first",
  });
  const selection = { provider: "gemini", model: "gemini-pro", choice: "opaque", revision: "account", verified: true };
  assert.deepEqual(planRequest("  Design a review team  ", selection), {
    description: "Design a review team",
    provider: "gemini",
    model: "gemini-pro",
    choice: "opaque",
    revision: "account",
  });
});

test("a retained legacy generation cannot reach managed workflow review", () => {
  const roles = [{ tags: ["newsletter"], allowed_tags: [] }];
  const policies = [{ tags: ["editorial"] }];
  const workflow = { channels: [] };
  assert.equal(hasManagedPlanReview({ workflow, roles, policies }), true);
  assert.equal(hasManagedPlanReview({ workflow: {}, roles, policies }), false);
  assert.equal(hasManagedPlanReview({ workflow, roles: [{ tags: ["newsletter"] }], policies }), false);
  assert.equal(hasManagedPlanReview({ workflow, roles, policies: [{}] }), false);
});

test("plan generation tickets cannot be reused across inputs or scoped as a creation job", async () => {
  const jobs = studioJobs();
  const id = randomUUID();
  let calls = 0;
  const generate = async () => { calls++; return { status: 200, payload: { ok: true, plan: {} } }; };
  assert.equal(jobs.submit("default", "project/plan", id, "a", generate).status, 202);
  assert.equal(jobs.submit("default", "project/plan", id, "a", generate).status, 202);
  assert.equal(jobs.submit("default", "project/plan", id, "b", generate).status, 409);
  assert.equal(jobs.submit("default", "create-guided-project", id, "a", generate).status, 400);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls, 1);
  assert.equal(jobs.status("demo", "project/plan", id).status, 404);
  assert.equal(jobs.status("default", "project/plan", id).status, 200);
});
