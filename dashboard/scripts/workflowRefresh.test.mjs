import assert from "node:assert/strict";
import test from "node:test";
import { loadWorkflow } from "../src/lib/api.ts";
import { createWorkflowSnapshot } from "../src/lib/workflowSnapshot.ts";

test("workflow requests preserve the organization path and cancellation signal", async (t) => {
  const controller = new AbortController();
  globalThis.window = { location: { pathname: "/o/sample/workflow" } };
  t.after(() => { delete globalThis.window; });
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ sessions: [] }));

  assert.deepEqual(await loadWorkflow(123, controller.signal), { data: { sessions: [] }, error: null });
  assert.deepEqual(fetch.mock.calls[0].arguments, ["/data/orgs/sample/workflow.json?t=123", {
    signal: controller.signal,
  }]);
});

test("an initial partial response keeps team maps and errors never replace a good snapshot", async () => {
  const team_maps = { current: { roles: [], policies: [], workflows: [] } };
  const good = { team_maps, sessions: [], generated_at: "2026-12-28T14:00:00Z" };
  const results = [
    { data: { ok: false, error: "private backend detail", team_maps }, error: null },
    { data: good, error: null },
    { data: null, error: "private transport detail" },
    { data: {}, error: null },
    { data: { ok: false, error: "private backend detail", team_maps: {} }, error: null },
    { data: good, error: null },
  ];
  let snapshot;
  const workflow = createWorkflowSnapshot(async () => results.shift(), () => true, (value) => { snapshot = value; });

  await workflow.refresh();
  assert.deepEqual(snapshot.payload.team_maps, team_maps);
  assert.equal(snapshot.payload.error, undefined);
  assert.equal(snapshot.loaded, true);
  assert.match(snapshot.error, /history is unavailable/);

  await workflow.refresh();
  assert.equal(snapshot.payload, good);
  assert.equal(snapshot.error, null);

  for (let attempt = 0; attempt < 3; attempt += 1) {
    await workflow.refresh();
    assert.equal(snapshot.payload, good);
    assert.match(snapshot.error, /last available snapshot/);
  }

  await workflow.refresh();
  assert.equal(snapshot.error, null);
  assert.equal(snapshot.refreshing, false);
});

test("polling waits for completion, pauses when hidden and cancels on cleanup", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let visible = true;
  const requests = [];
  const changes = [];
  const workflow = createWorkflowSnapshot((cacheBust, signal) => new Promise((resolve) => {
    requests.push({ cacheBust, signal, resolve });
  }), () => visible, (value) => changes.push(value));
  const payload = { data: { sessions: [] }, error: null };

  const initial = workflow.refresh();
  workflow.setFollow(true);
  t.mock.timers.tick(20_000);
  await workflow.refresh();
  assert.equal(requests.length, 1);
  requests[0].resolve(payload);
  await initial;

  t.mock.timers.tick(9_999);
  assert.equal(requests.length, 1);
  t.mock.timers.tick(1);
  assert.equal(requests.length, 2);
  requests[1].resolve(payload);
  await Promise.resolve();
  await Promise.resolve();

  visible = false;
  workflow.visibilityChanged();
  t.mock.timers.tick(10_000);
  assert.equal(requests.length, 2);

  workflow.setFollow(false);
  visible = true;
  workflow.visibilityChanged();
  t.mock.timers.tick(10_000);
  assert.equal(requests.length, 2);

  visible = false;
  const manual = workflow.refresh();
  assert.equal(requests.length, 3);
  requests[2].resolve(payload);
  await manual;

  workflow.setFollow(true);
  visible = true;
  workflow.visibilityChanged();
  assert.equal(requests.length, 4);
  const changeCount = changes.length;
  workflow.stop();
  assert.equal(requests[3].signal.aborted, true);
  requests[3].resolve(payload);
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(changes.length, changeCount);
  t.mock.timers.tick(10_000);
  assert.equal(requests.length, 4);
});
