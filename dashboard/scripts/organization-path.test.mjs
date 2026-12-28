import assert from "node:assert/strict";
import {test} from "node:test";
import {organizationPath} from "../src/lib/organizationPath.ts";

test("organization switch preserves section without carrying over a selection or search", () => {
  assert.equal(organizationPath("next", "/evals?q=old#case"), "/o/next/evals");
  assert.equal(organizationPath("next", "/agents/role-tester"), "/o/next/agents");
  assert.equal(organizationPath("next", "/traces/private-id/"), "/o/next/traces");
  assert.equal(organizationPath("next", "/"), "/o/next/");
  assert.equal(organizationPath("next", "/o/prior/agents"), "/o/next/");
});
