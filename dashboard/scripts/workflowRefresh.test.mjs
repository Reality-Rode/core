import assert from "node:assert/strict";
import test from "node:test";
import { loadEvalsResult, loadHistoryResult, loadMetricsResult, loadWorkflow } from "../src/lib/api.ts";
import { loadStudioCatalog, mergeWorkflow } from "../src/lib/studioCatalog.ts";
import { createWorkflowSnapshot } from "../src/lib/workflowSnapshot.ts";

const catalog = { workflow: { team_maps: {}, teams: [] }, knowledge: [] };

test("newer definitions replace stale membership without changing the activity timestamp", () => {
  const old = {
    team_maps: { current: { roles: ["old"] } }, teams: [{ id: "removed" }],
    workflow_assignment_team_ids: ["removed"], sessions: [{ id: "run1" }],
    generated_at: "2026-12-01T00:00:00Z",
  };
  const fresh = { team_maps: { current: { roles: ["new"] } }, generated_at: "2026-12-02T00:00:00Z" };
  const combined = mergeWorkflow(fresh, old);
  assert.equal(combined.team_maps, fresh.team_maps);
  assert.equal(combined.teams, undefined);
  assert.equal(combined.workflow_assignment_team_ids, undefined);
  assert.equal(combined.sessions, old.sessions);
  assert.equal(combined.generated_at, old.generated_at);
  assert.equal(mergeWorkflow(old, fresh), fresh);
  assert.equal(mergeWorkflow(old, { ...fresh, ok: false }).team_maps, old.team_maps);
});

test("catalog requests coalesce for one organization and survive StrictMode cleanup", async (t) => {
  const requests = [];
  t.mock.method(globalThis, "fetch", (url, { signal }) => new Promise(resolve => {
    requests.push({ url, signal, resolve });
  }));
  const old = new AbortController();
  const replacement = new AbortController();
  const first = loadStudioCatalog("one", old.signal);
  old.abort();
  const current = loadStudioCatalog("one", replacement.signal);
  const other = loadStudioCatalog("two", replacement.signal);

  await assert.rejects(first, { name: "AbortError" });
  assert.deepEqual(requests.map(({ url }) => url), ["/data/orgs/one/catalog.json", "/data/orgs/two/catalog.json"]);
  assert.equal(requests[0].signal.aborted, false);
  requests[1].resolve(Response.json({ ...catalog, knowledge: [{ id: "two" }] }));
  requests[0].resolve(Response.json(catalog));
  assert.deepEqual(await current, catalog);
  assert.equal((await other).knowledge[0].id, "two");
});

test("a shared request is canceled after the last consumer leaves", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", (_url, { signal }) => new Promise((_resolve, reject) => {
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  }));
  const first = new AbortController();
  const second = new AbortController();
  const loadFirst = loadStudioCatalog("cancel", first.signal);
  const loadSecond = loadStudioCatalog("cancel", second.signal);
  assert.equal(fetch.mock.callCount(), 1);
  const { signal } = fetch.mock.calls[0].arguments[1];

  first.abort();
  await assert.rejects(loadFirst, { name: "AbortError" });
  assert.equal(signal.aborted, false);
  second.abort();
  await assert.rejects(loadSecond, { name: "AbortError" });
  assert.equal(signal.aborted, true);
});

test("a missing catalog falls back only to the organization's definitions", async (t) => {
  for (const response of [new Response(null, { status: 404 }), new Response("<html></html>", {
    headers: { "content-type": "text/html" },
  })]) {
    const requests = [];
    const fetch = t.mock.method(globalThis, "fetch", async (url) => {
      requests.push(url);
      if (url.endsWith("catalog.json")) return response;
      if (url.endsWith("workflow.json")) return Response.json({ ...catalog.workflow, sessions: [{ session_id: "history" }] });
      return Response.json([{ id: "role-one" }]);
    });
    const result = await loadStudioCatalog("preview", new AbortController().signal);
    assert.deepEqual(requests, ["catalog.json", "workflow.json", "knowledge.json"].map(name => "/data/orgs/preview/" + name));
    assert.deepEqual(result.workflow.team_maps, catalog.workflow.team_maps);
    assert.equal(result.workflow.sessions, undefined);
    assert.deepEqual(result.knowledge, [{ id: "role-one" }]);
    fetch.mock.restore();
  }
});

test("a temporary catalog failure can be retried without triggering the heavy legacy paths", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json(catalog));
  fetch.mock.mockImplementationOnce(async () => new Response(null, { status: 503 }));
  const signal = new AbortController().signal;

  await assert.rejects(loadStudioCatalog("retry", signal), /503/);
  assert.deepEqual(await loadStudioCatalog("retry", signal), catalog);
  assert.deepEqual(fetch.mock.calls.map(call => call.arguments[0]), ["/data/orgs/retry/catalog.json", "/data/orgs/retry/catalog.json"]);
});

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

function slowFetch(t) {
  const requests = [];
  t.mock.method(globalThis, "fetch", (url, { signal } = {}) => new Promise((resolve, reject) => {
    requests.push({ name: url.split("/").pop(), answer: (body) => resolve(new Response(body)) });
    signal?.addEventListener("abort", () => reject(signal.reason), { once: true });
  }));
  globalThis.window = { location: { pathname: "/o/studio/" } };
  t.after(() => { delete globalThis.window; });
  return { requests, names: () => requests.map(({ name }) => name) };
}
const settled = () => new Promise(resolve => setImmediate(resolve));

test("slow reports use three connections and leave the rest for pages, teams and Activity", async (t) => {
  const { requests, names } = slowFetch(t);
  const reports = [loadMetricsResult(), loadEvalsResult(), loadHistoryResult(), loadHistoryResult()];
  const activity = loadWorkflow();
  await settled();
  assert.deepEqual(names().sort(), ["evals.json", "history.jsonl", "metrics.json", "workflow.json"]);

  const bodies = { "evals.json": "[]", "history.jsonl": "line" };
  for (const request of [...requests]) request.answer(bodies[request.name] ?? "{}");
  await settled();
  assert.equal(requests.length, 5);
  requests.at(-1).answer("later");
  assert.deepEqual((await Promise.all(reports)).map(({ data }) => data), [{}, [], "line", "later"]);
  assert.deepEqual((await activity).data, {});
});

test("leaving a page frees its connections and never sends the reports still waiting", async (t) => {
  const { requests, names } = slowFetch(t);
  const page = new AbortController();
  const left = Array.from({ length: 4 }, () => loadMetricsResult(page.signal));
  await settled();
  assert.equal(requests.length, 3);
  page.abort();
  assert.ok((await Promise.all(left)).every(({ error }) => error));

  const next = [loadHistoryResult(), loadEvalsResult(page.signal), loadEvalsResult()];
  await settled();
  assert.deepEqual(names().slice(3), ["history.jsonl", "evals.json"]);
  requests.at(-2).answer("");
  requests.at(-1).answer("[]");
  assert.deepEqual((await Promise.all(next)).map(({ error }) => Boolean(error)), [false, true, false]);
});

test("the page on screen goes before reports left over from an earlier page", async (t) => {
  const { requests, names } = slowFetch(t);
  const all = Array.from({ length: 5 }, () => loadMetricsResult());
  window.location.pathname = "/o/studio/evals";
  all.push(loadEvalsResult());
  await settled();
  for (const name of ["evals.json", "metrics.json", "metrics.json"]) {
    requests.shift().answer("null");
    await settled();
    assert.equal(names().at(-1), name);
  }
  for (const request of requests) request.answer("null");
  assert.ok((await Promise.all(all)).every(({ error }) => error === null));
});

test("a failed report frees its connection", async (t) => {
  let calls = 0;
  t.mock.method(globalThis, "fetch", async () => {
    calls += 1;
    if (calls % 2) throw new Error("offline");
    return new Response("", { status: 503 });
  });
  globalThis.window = { location: { pathname: "/o/studio/" } };
  t.after(() => { delete globalThis.window; });
  const results = await Promise.all(Array.from({ length: 6 }, () => loadMetricsResult()));
  assert.equal(calls, 6);
  assert.ok(results.every(({ error }) => error));
});
