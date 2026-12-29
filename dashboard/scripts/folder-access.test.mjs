import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { deepEqual, match } from "node:assert/strict";

const read = (path) => readFile(new URL(path, import.meta.url), "utf8");

test("Studio renders the built-in folder policy independently of catalog rows", async () => {
  const [studio, policy] = await Promise.all([
    read("../src/pages/Studio.tsx"),
    read("../src/components/FolderAccessPolicy.tsx"),
  ]);
  match(studio, /activeTab === "policies" \? <FolderAccessPolicy \/>/);
  match(policy, /Core policy · all teams/);
  match(policy, /native permission prompt or ask the user in chat/);
  match(policy, /exact minimum local folder/);
  match(policy, /whether access is read or write/);
  match(policy, /Wait for explicit approval/);
  match(policy, /Denial or silence keeps the operation blocked/);
  match(policy, /for this task/);
  match(policy, /Never expand a role, assignment, or sandbox/);
  match(policy, /never treat approval as a lasting grant/);
  deepEqual((studio.match(/<FolderAccessPolicy \/>/g) ?? []).length, 1);
});
