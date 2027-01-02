import assert from "node:assert/strict";
import test from "node:test";
import { listTeamDirectories, saveTeamDirectories } from "../src/lib/api.ts";

test("the directory API reads and saves the selected team's local checkout with its version", async t => {
  const original = Object.getOwnPropertyDescriptors(globalThis);
  t.after(() => {
    for (const key of ["document", "window", "fetch"]) {
      if (original[key]) Object.defineProperty(globalThis, key, original[key]);
      else Reflect.deleteProperty(globalThis, key);
    }
  });
  const settings = { ok: true, teams: { dev: ["/work"] }, repositories: { dev: "/work/src" }, version: "v1" };
  const calls: unknown[] = [];
  Object.assign(globalThis, {
    document: { querySelector: () => ({ getAttribute: () => "fixture" }) },
    window: { location: { pathname: "/o/example/settings" } },
    fetch: async (url: string, init: RequestInit) => {
      calls.push([url, JSON.parse(String(init.body))]);
      return Response.json(settings);
    },
  });
  const current = await listTeamDirectories();
  assert.equal(current.repositories?.dev, "/work/src");
  for (const repository of ["/work/another", ""]) {
    const update = { team_id: "dev", directories: current.teams.dev, repository, version: current.version };
    await saveTeamDirectories(update);
    assert.deepEqual(calls.at(-1), ["/api/orgs/example/author/save-team-directories", update]);
  }
});
