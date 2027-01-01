import { activityLink, activityView, costLabel, coverage, featureUse, groupWork, itemRoster,
  membership, sessionPoller, shared, sortFeatureUse, outside, totals, uniqueUsage } from "../src/lib/featureUse.ts";
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  createBoardPoller, createBoardSaver, durationWords, featureStatus, findFeature, groupBoard, labelProjects, POLL_MS,
  READING_MS, readingWords, savingStore, sortFeatures, tokenUse,
} from "../src/lib/projectBoard.ts";

const NOW = Date.parse("2026-12-30T12:00:00Z");
const ago = minutes => new Date(NOW - minutes * 60_000).toISOString();

const feature = (id, extra = {}) => ({
  id, project_id: "p1", name: id, named: false, sessions: 1, managed_runs: 0, last_activity: ago(60),
  last_result: null, attention: null, sent_back_at: null, role_id: null, done_at: null, merged: [], ...extra,
});
const project = (id, extra = {}) => ({ id, name: id, named: false, unsorted: 0, unsorted_last_activity: null, ...extra });

test("status follows done, then attention, then recent activity", () => {
  assert.equal(featureStatus(feature("a", { last_activity: ago(2) }), NOW).time, "Active 2 min ago");
  assert.equal(featureStatus(feature("a", { last_activity: ago(15) }), NOW).key, "active");
  assert.equal(featureStatus(feature("a", { last_activity: ago(16) }), NOW).time, "Quiet for 16 min");
  assert.equal(featureStatus(feature("a", { last_activity: ago(3 * 24 * 60) }), NOW).time, "Quiet for 3 days");
  assert.equal(featureStatus(feature("a", { last_activity: null }), NOW).time, "No activity time recorded");
  assert.equal(featureStatus(feature("a", { last_activity: ago(1), attention: "failed" }), NOW).key, "attention");
  assert.match(featureStatus(feature("a", { attention: "sent_back" }), NOW).note, /sent work back/);
  const done = feature("a", { attention: "failed", done_at: ago(30), last_activity: ago(60) });
  assert.deepEqual([featureStatus(done, NOW).key, featureStatus(done, NOW).note], ["done", null]);
  assert.equal(featureStatus({ ...done, last_activity: ago(1) }, NOW).note, "New activity since you marked it done");
  assert.equal(featureStatus({ ...done, last_activity: ago(1) }, NOW).key, "done");
});

test("a feature is found by an earlier ID, but its own ID comes first", () => {
  const features = [feature("branch", { former: ["run", "old"] }), feature("old"), feature("plain")];
  assert.deepEqual(["branch", "run", "old", "gone"].map(id => findFeature(features, id)?.id), ["branch", "branch", "old", undefined]);
});

test("durations read plainly", () => {
  assert.deepEqual([0, 1, 59, 60, 125, 24 * 60, 50 * 60].map(minutes => durationWords(minutes * 60_000)),
    ["less than a minute", "1 min", "59 min", "1 hour", "2 hours", "1 day", "2 days"]);
});

test("features sort by status and then newest", () => {
  const sorted = sortFeatures([
    feature("done", { done_at: ago(1) }), feature("old", { last_activity: ago(500) }),
    feature("new", { last_activity: ago(100) }), feature("active", { last_activity: ago(1) }),
    feature("failed", { attention: "failed", last_activity: ago(900) }),
  ], NOW);
  assert.deepEqual(sorted.map(item => item.id), ["failed", "active", "new", "old", "done"]);
});

test("projects needing attention lead, search and status narrow the board", () => {
  const board = {
    version: "1", revision: 1,
    projects: [project("Recent"), project("Broken"), project("Loose", { unsorted: 2, unsorted_last_activity: ago(1) }), project("Empty")],
    features: [
      feature("walls", { project_id: "Recent", last_activity: ago(5) }),
      feature("camera", { project_id: "Broken", attention: "failed", last_activity: ago(900) }),
    ],
  };
  const groups = (query, status = "all") => groupBoard(board, NOW, { query, status });
  assert.deepEqual(groups("").map(group => group.project.id), ["Broken", "Loose", "Recent"]);
  assert.deepEqual(groups("CAM").map(group => group.project.id), ["Broken"]);
  assert.deepEqual(groups("recent")[0].features.map(item => item.id), ["walls"]);
  assert.equal(groups("loose")[0].showUnsorted, true);
  assert.deepEqual(groups("", "active").map(group => group.project.id), ["Recent"]);
  assert.deepEqual(groups("nothing"), []);
});

const item = (session, extra = {}) => ({
  key: session, kind: "session", session_id: session, run_id: null, title: "", role_id: null, workflow_id: null,
  provider: null, updated_at: null, last_result: null, sent_back_at: null, moved: false, ...extra,
});
const row = (id, sessions, total, extra = {}) =>
  ({ id, sessions, usage: total === null ? null : { total }, status: "final", ...extra });

test("token use counts a shared turn once and never turns missing into zero", () => {
  const rows = [row("t1", ["a", "b", "elsewhere"], 100), row("t1", ["a", "b"], 100), row("t2", ["a"], 20),
    row("x", ["c"], null, { status: "unavailable" }), row("other", ["z"], 999)];
  assert.deepEqual(tokenUse([item("a"), item("b")], { rows, missing: [] }),
    { recorded: 2, pieces: 2, partial: false, total: 120 });
  assert.deepEqual(tokenUse([item("a"), item("c")], { rows, missing: ["c"] }),
    { recorded: 1, pieces: 2, partial: true, total: 120 });
  assert.equal(tokenUse([item("a")], { rows, missing: ["a"] }).partial, true);
  assert.deepEqual(tokenUse([item("c"), item("none")], { rows, missing: ["c"] }), { recorded: 0, pieces: 2 });
  assert.deepEqual(tokenUse([], { rows, missing: [] }), { recorded: 0, pieces: 0 });
});

test("token use matches saved file names and managed runs", () => {
  const rows = [row("t1", ["chat_1"], 5), row("t2", [], 7, { workflow_run_ids: ["run-9"] })];
  assert.deepEqual(tokenUse([item("chat:1"), item("m", { kind: "managed_run", session_id: null, run_id: "run-9" })],
    { rows, missing: [] }), { recorded: 2, pieces: 2, partial: false, total: 12 });
});

test("token use counts Claude Code rows as the usage export writes them", () => {
  // One row per session and model. Reasoning is unknown and cache writes are listed apart.
  const claude = (session, model, input, output) => ({
    id: `claude-code:${session}:anthropic:${model}`, stage: "direct", sessions: [session], workflow_run_ids: ["run-1"],
    model, provider: "anthropic", tier: null, calls: 2, status: "final",
    usage: {
      input, cached: 10, cache_write: 30, cache_write_5m: 20, cache_write_1h: 10, output,
      uncached: input - 10, reasoning: null, other_output: output, total: input + output,
    },
  });
  const rows = [
    claude("lead", "claude-opus", 1000, 50), claude("lead", "claude-haiku", 200, 5), claude("helper", "claude-opus", 300, 20),
    { id: "session:quiet", sessions: ["quiet"], workflow_run_ids: ["run-1"], usage: null, status: "unavailable", usage_status: "unavailable" },
  ];
  const usage = { rows, missing: ["quiet"] };
  assert.deepEqual(tokenUse([item("lead")], usage), { recorded: 1, pieces: 1, partial: false, total: 1255 });
  assert.deepEqual(tokenUse([item("lead"), item("helper")], usage), { recorded: 2, pieces: 2, partial: false, total: 1575 });
  // The page shows this as "Not recorded".
  assert.deepEqual(tokenUse([item("quiet")], usage), { recorded: 0, pieces: 1 });
  assert.deepEqual(tokenUse([item("lead"), item("helper"), item("quiet")], usage),
    { recorded: 2, pieces: 3, partial: true, total: 1575 });
});

const settle = () => new Promise(resolve => setImmediate(resolve));
const boardBody = (version, revision = 1) => ({ version, revision, projects: [], features: [] });
const json = (body, etag) => new Response(JSON.stringify(body), {
  status: 200, headers: { "Content-Type": "application/json", ETag: etag },
});

function harness(t, replies) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const calls = [];
  const states = [];
  const page = { visible: true };
  const poller = createBoardPoller({
    url: "/board",
    isVisible: () => page.visible,
    onChange: state => states.push(state),
    request: async (url, init) => {
      calls.push(init);
      return replies.shift()?.() ?? new Response(null, { status: 304 });
    },
  });
  t.after(() => poller.stop());
  const tick = async (ms = POLL_MS) => { t.mock.timers.tick(ms); await settle(); };
  return { poller, calls, states, page, tick };
}

test("polling sends the last version and a 304 changes nothing", async t => {
  const { poller, calls, states, tick } = harness(t, [() => json(boardBody("v1"), '"v1"')]);
  poller.start();
  await settle();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].headers["If-None-Match"], undefined);
  await tick();
  assert.equal(calls[1].headers["If-None-Match"], '"v1"');
  await tick();
  assert.equal(calls.length, 3);
  assert.equal(states.length, 1);
});

test("a first read is asked again at once and never shown as a board", async t => {
  const reading = done => () => json({ reading: { done, total: 1353 } });
  const { poller, calls, states, page, tick } = harness(t, [
    reading(430), reading(900), () => json(boardBody("v1"), '"v1"'),
  ]);
  poller.start();
  await settle();
  assert.deepEqual([states.at(-1).board, states.at(-1).reading], [null, { done: 430, total: 1353 }]);
  assert.equal(readingWords(states.at(-1).reading),
    "Reading your records: 430 of 1,353. This is only slow the first time.");
  page.visible = false;
  poller.visibilityChanged();
  await tick(60_000);
  assert.equal(calls.length, 1);
  page.visible = true;
  poller.visibilityChanged();
  await settle();
  assert.equal(states.at(-1).board, null);
  await tick(READING_MS);
  assert.deepEqual([states.at(-1).board.version, states.at(-1).reading], ["v1", null]);
  assert.equal(calls[2].headers["If-None-Match"], undefined);
  await tick(READING_MS);
  assert.equal(calls.length, 3, "back to the ordinary interval");
});

test("a hidden tab asks nothing and asks again when shown", async t => {
  const { poller, calls, page, tick } = harness(t, [() => json(boardBody("v1"), '"v1"')]);
  page.visible = false;
  poller.start();
  await tick(60_000);
  assert.equal(calls.length, 0);
  page.visible = true;
  poller.visibilityChanged();
  await settle();
  assert.equal(calls.length, 1);
  page.visible = false;
  poller.visibilityChanged();
  await tick(60_000);
  assert.equal(calls.length, 1);
});

test("requests never overlap and a forced reload follows the one in flight", async t => {
  let release;
  const held = () => new Promise(resolve => { release = () => resolve(json(boardBody("v1"), '"v1"')); });
  const { poller, calls, states, tick } = harness(t, [held, () => json(boardBody("v2", 2), '"v2"')]);
  poller.start();
  await settle();
  poller.visibilityChanged();
  await tick(60_000);
  assert.equal(calls.length, 1);
  const reload = poller.refresh(true);
  release();
  await reload;
  assert.equal(calls.length, 2);
  assert.equal(calls[1].headers["If-None-Match"], undefined);
  assert.equal(states.at(-1).board.version, "v2");
});

test("a failure keeps the last board and leaving aborts", async t => {
  const { poller, calls, states, tick } = harness(t, [
    () => json(boardBody("v1"), '"v1"'), () => new Response("{}", { status: 503 }),
  ]);
  poller.start();
  await settle();
  await tick();
  assert.equal(states.at(-1).board.version, "v1");
  assert.match(states.at(-1).error, /503/);
  await tick();
  assert.equal(states.at(-1).error, null);
  poller.stop();
  assert.equal(calls[0].signal.aborted, true);
  await tick(60_000);
  assert.equal(calls.length, 3);
});

test("a copy without the service says so and stops asking", async t => {
  const { poller, calls, states, tick } = harness(t, [
    () => new Response("<!doctype html>", { headers: { "Content-Type": "text/html" } }),
  ]);
  poller.start();
  await settle();
  assert.equal(states.at(-1).missing, true);
  await tick(60_000);
  assert.equal(calls.length, 1);
});

test("a feature is held for one successful poll that lacks it, not two", async t => {
  const withFeature = (version, ids) => () => json({ ...boardBody(version), features: ids.map(id => feature(id)) }, `"${version}"`);
  const { poller, states, tick } = harness(t, [
    withFeature("v1", ["a", "b"]), withFeature("v2", ["b"]), () => new Response("{}", { status: 503 }),
  ]);
  const held = () => states.at(-1).held.map(item => item.id);
  poller.start();
  await settle();
  await tick();
  assert.deepEqual(held(), ["a"]);
  await tick();
  assert.deepEqual(held(), ["a"], "a failed poll does not count");
  await tick();
  assert.deepEqual(held(), [], "a 304 confirms the feature is gone");
});

test("a second changed board also confirms a missing feature, and a returning one is not held", async t => {
  const withFeature = (version, ids) => () => json({ ...boardBody(version), features: ids.map(id => feature(id)) }, `"${version}"`);
  const { poller, states, tick } = harness(t, [
    withFeature("v1", ["a", "b"]), withFeature("v2", ["b"]), withFeature("v3", ["a", "b"]),
    withFeature("v4", ["b"]), withFeature("v5", ["b", "c"]),
  ]);
  const held = () => states.at(-1).held.map(item => item.id);
  poller.start();
  await settle();
  for (const expected of [["a"], [], ["a"], []]) {
    await tick();
    assert.deepEqual(held(), expected);
  }
});

test("projects with the same name are numbered the same way in any order", () => {
  const list = [project("b2", { name: "example-game" }), project("a1", { name: "example-game" }), project("c3")];
  const labels = projects => Object.fromEntries(labelProjects(projects).map(item => [item.id, item.label]));
  const expected = { a1: "example-game", b2: "example-game (2)", c3: "c3" };
  assert.deepEqual(labels(list), expected);
  assert.deepEqual(labels([...list].reverse()), expected);
  const board = { version: "1", revision: 1, features: [], projects: labelProjects(list.map(item => ({ ...item, unsorted: 1 }))) };
  assert.deepEqual(groupBoard(board, NOW, { query: "(2)", status: "all" }).map(group => group.project.id), ["b2"]);
});

test("saves use the newest revision and reload after a refusal", async () => {
  let revision = 4;
  const sent = [];
  let reloads = 0;
  const replies = [{ revision: 5, feature_id: "f" }, { revision: 6 }, new Error("The board changed."), { revision: 9 }];
  const save = createBoardSaver({
    revision: () => revision,
    reload: async () => { reloads += 1; },
    send: async body => {
      sent.push(body.revision);
      const reply = replies.shift();
      if (reply instanceof Error) throw reply;
      return reply;
    },
  });
  const change = { action: "done", feature_id: "f", done: true };
  assert.deepEqual(await save(change), { error: null, featureId: "f" });
  await save(change);
  assert.deepEqual(await save(change), { error: "The board changed." });
  revision = 8;
  await save(change);
  assert.deepEqual(sent, [4, 5, 6, 8]);
  assert.equal(reloads, 4);
});

test("a second save is not sent while one is in flight", async () => {
  let release;
  let sends = 0;
  const states = [];
  const unsubscribe = savingStore.subscribe(() => states.push(savingStore.get()));
  const save = createBoardSaver({
    revision: () => 1, reload: async () => {},
    send: () => { sends += 1; return new Promise(resolve => { release = () => resolve({ revision: 2 }); }); },
  });
  const other = createBoardSaver({ revision: () => 1, reload: async () => {}, send: async () => ({ revision: 3 }) });
  const change = { action: "done", feature_id: "f", done: true };
  const first = save(change);
  assert.equal(savingStore.get(), true);
  assert.match((await save(change)).error, /still saving/);
  assert.match((await other(change)).error, /still saving/);
  release();
  await first;
  unsubscribe();
  assert.equal(sends, 1);
  assert.deepEqual(states, [true, false]);
});

const roster = [
  { id: "a", sessions: ["chat_1", "helper", "silent"], managed_runs: ["run"] },
  { id: "b", sessions: ["other"], managed_runs: [] },
];
const receipt = (id, sessions, total, cost, roles = ["maker"]) => ({
  id, sessions, usage: total == null ? null : { total }, cost, roles,
});

test("exclusive, shared and outside work reconcile to unique measured receipts", () => {
  const rows = [
    receipt("one", ["chat_1"], 10, 1),
    receipt("one", ["helper"], 10, 1, ["reviewer"]),
    receipt("two", ["helper"], 20, null),
    receipt("three", ["helper", "other"], 30, 3),
    receipt("four", ["other", "loose"], 40, 4),
    receipt("five", ["loose"], 50, 5),
    receipt("six", [], 60, 6),
    receipt("seven", ["silent"], null, null),
    { ...receipt("eight", ["other"], 100, 5), status: "unavailable" },
  ];
  const report = featureUse(roster, { rows, missing: ["silent", "lost"] });
  const [a, b] = report.features;
  assert.deepEqual([a.sessions, a.recorded, a.tokens, a.cost, a.unpriced], [3, 2, 30, 1, true]);
  assert.deepEqual(a.roles.map(r => [r.role, r.tokens, r.sessions]), [["Several roles", 10, 2], ["maker", 20, 2]]);
  assert.equal(b.measured, 0);
  assert.deepEqual([a.shared.tokens, b.shared.tokens, report.shared.tokens], [30, 70, 70]);
  assert.deepEqual([report.outside.tokens, report.outside.sessions], [110, 2]);
  const parts = [a, b, report.shared, report.outside];
  assert.equal(parts.reduce((n, part) => n + part.tokens, 0), 210);
  assert.equal(parts.reduce((n, part) => n + part.cost, 0), 19);
  const ledger = totals(uniqueUsage(rows));
  assert.deepEqual(report.total, ledger);
  for (const field of ["tokens", "cost", "measured", "priced"]) {
    assert.equal(parts.reduce((sum, part) => sum + part[field], 0), ledger[field]);
  }
  assert.equal(costLabel(report.total), "At least $19.0000");
  assert.equal(coverage(a), "Recorded for 2 of 3 sessions");
  assert.equal(coverage(b), "Not recorded");
  assert.equal(costLabel(b), "Not recorded");
});

test("membership changes reclassify usage and history without changing receipts", () => {
  const data = { rows: [receipt("one", ["chat_1", "other"], 10, 1)], missing: [] };
  const index = membership(roster);
  assert.equal(index.group(["chat:1"]), "a");
  assert.equal(index.group(["chat_1", "other"]), shared);
  assert.equal(index.group(["unknown"]), outside);
  assert.equal(index.runs.get("run"), "a");
  assert.equal(featureUse(roster, data).shared.tokens, 10);
  const merged = [{ ...roster[0], sessions: ["chat_1", "other"] }];
  assert.equal(featureUse(merged, data).features[0].tokens, 10);
  assert.equal(membership(merged).group(["other"]), "a");
});

test("session membership stays absent on static and network copies", async t => {
  for (const response of [new Response("<html>"), new Response(null, { status: 404 })]) {
    const states = [];
    const poll = sessionPoller("default", state => states.push(state), async () => response, () => true);
    t.after(poll.stop);
    await poll.refresh();
    assert.equal(states.at(-1).missing, true);
    assert.equal(states.at(-1).board, null);
  }
});

test("session membership waits for a complete board and retries progress promptly", async t => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const states = [];
  const replies = [json({ reading: { done: 1, total: 3 } }), json({ version: "v", features: roster }, '"v"')];
  const poll = sessionPoller("default", state => states.push(state), async url => {
    assert.equal(url, "/api/orgs/default/projects/sessions");
    return replies.shift();
  }, () => true);
  t.after(poll.stop);
  await poll.refresh();
  assert.equal(states.at(-1).board, null);
  assert.equal(states.at(-1).reading.done, 1);
  t.mock.timers.tick(READING_MS);
  await settle();
  assert.deepEqual(states.at(-1).board.features, roster);
});

test("missing prices, missing counts and measured zero have different labels", () => {
  const unpriced = receipt("one", ["helper"], 15, null, ["maker", "reviewer"]);
  const zero = receipt("zero", ["chat_1"], 0, 0);
  const missing = { ...receipt("missing", ["silent"], 10, 10), usage: { total: null } };
  const unavailable = { ...receipt("absent", ["other"], 10, 10), usage_status: "unavailable" };
  const report = featureUse(roster, { rows: [unpriced, zero, missing, unavailable], missing: [] });
  const [a, b] = report.features;
  assert.equal(costLabel(totals([unpriced])), "Price unavailable");
  assert.equal(costLabel(totals([zero])), "$0.0000");
  assert.equal(costLabel(totals([missing])), "Not recorded");
  assert.equal(coverage(a), "Recorded for 2 of 3 sessions");
  assert.equal(coverage(b), "Not recorded");
  assert.equal(a.roles.find(r => r.role === "Several roles").tokens, 15);
  assert.equal(report.total.tokens, 15);
  assert.equal(report.total.cost, 0);
  assert.equal(costLabel(report.total), "Price unavailable");
});

test("a single feature page excludes the same shared rows as the complete board", () => {
  const items = [{ session_id: "different:id", file_stem: "chat_1" },
    { session_id: "helper" }, { session_id: "silent" }, { run_id: "run" }];
  const data = { rows: [receipt("one", ["chat_1", "helper"], 8, 2),
    receipt("two", ["helper", "other"], 5, 1), receipt("three", ["helper", "loose"], 4, 1)], missing: [] };
  const { features: [detail] } = featureUse([itemRoster("a", items)], data);
  const { features: [all] } = featureUse(roster, data);
  assert.deepEqual([detail.tokens, detail.shared.tokens, detail.recorded, detail.sessions], [8, 9, 2, 3]);
  assert.deepEqual(detail.shared, all.shared);
  assert.deepEqual(detail.roles, all.roles);
  assert.deepEqual(itemRoster("a", [{ session_id: "a\u{1f303}b" }]).sessions, ["a_b"]);
});

test("reviewed and managed runs, sessions and shared work group once in activity order", () => {
  const index = membership([...roster, { id: "c", sessions: ["route-abc"], managed_runs: [] }]);
  assert.equal(index.reviewed("route-abc"), "c");
  assert.equal(index.reviewed("run"), "a");
  assert.equal(index.reviewed("missing"), outside);
  const sessions = ["helper", "other", "chat:1", "loose"];
  assert.deepEqual(groupWork(sessions, sid => index.group([sid])),
    [["a", ["helper", "chat:1"]], ["b", ["other"]], [outside, ["loose"]]]);
  const collision = [...roster, { id: "other", sessions: ["helper"], managed_runs: [] }];
  const report = featureUse(collision, { rows: [receipt("one", ["helper"], 7, 1)], missing: [] });
  assert.deepEqual(report.features.map(f => f.shared.tokens), [7, 0, 7]);
  assert.equal(report.shared.tokens, 7);
  const detail = itemRoster("a", [{ file_stem: "helper", shared_stem: true }]);
  const result = featureUse([detail], { rows: [receipt("one", ["helper"], 7, 1)], missing: [] });
  assert.equal(result.features[0].shared.tokens, 7);
  assert.equal(result.features[0].measured, 0);
});

test("feature views preserve explicit links and filters through the trace inspector", () => {
  assert.equal(activityView(true, null), "features");
  assert.equal(activityView(false, null), "sessions");
  assert.equal(activityView(false, "features"), "sessions");
  for (const mode of ["sessions", "groups", "all"]) {
    for (const board of [true, false]) assert.equal(activityView(board, mode), mode);
  }
  const query = new URLSearchParams("feature=a&view=features&flow=delivery&trace=one");
  const link = activityLink("group=team", query, true);
  assert.equal(link, "?group=team&flow=delivery&feature=a&view=features");
  assert.equal(activityLink("group=team", new URLSearchParams(link), true), link);
  assert.equal(activityLink("group=team", query, false), "?group=team&flow=delivery");
});

test("the rendered feature report orders costs, labels gaps and links to the scoped project", async () => {
  const { runnerImport, normalizePath } = await import("vite");
  const { fileURLToPath } = await import("node:url");
  const { createElement: h } = await import("react");
  const { MemoryRouter } = await import("react-router-dom");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const src = normalizePath(fileURLToPath(new URL("../src", import.meta.url)));
  const { module: { FeatureCosts } } = await runnerImport(src + "/components/FeatureCosts.tsx", {
    configFile: false, envDir: false, resolve: { alias: { "@": src } },
  });
  const features = roster.map((f, i) => ({ ...f, name: i ? "Map" : "Road", project: "City" }));
  const ledger = { rows: [receipt("one", ["helper"], 10, 1), receipt("two", ["other"], 11, 4),
    receipt("three", ["helper"], 12, null, ["maker", "tester"]),
    receipt("four", ["helper", "other"], 13, 2)], missing: ["silent"] };
  const { module: { TokenUse } } = await runnerImport(src + "/components/projects/TokenUse.tsx", {
    configFile: false, envDir: false, resolve: { alias: { "@": src } },
  });
  const panel = noItems => renderToStaticMarkup(h(TokenUse, { feature: "a", items: null, noItems }));
  assert.match(panel(false), /Loading cost and tokens/);
  assert.match(panel(true), /Cost and tokens are unavailable/);
  const html = renderToStaticMarkup(h(MemoryRouter, null, h(FeatureCosts, { features, ledger, scope: "group=city" })));
  assert.ok(html.indexOf("Map (City)") >= 0 && html.indexOf("Map (City)") < html.indexOf("Road (City)"));
  assert.match(html, /At least \$7\.0000/);
  assert.match(html, /Recorded for 1 of 3 sessions/);
  assert.match(html, /<caption[^>]*>Recorded work by role/);
  assert.match(html, /<th scope="row"[^>]*>Several roles/);
  assert.match(html, /Price unavailable/);
  assert.match(html, /Shared with other work/);
  assert.match(html, /Not in a feature/);
  assert.match(html, /href="\/projects\?group=city&amp;feature=a"/);
  assert.equal(html.match(/public prices/g).length, 1);
});

test("all four sorts use numeric totals and absolute activity times", () => {
  const features = roster.map((f, i) => ({ ...f, last_activity: i ? "2027-01-01T02:00:00Z" : "2027-01-01T03:00:00+05:00" }));
  const report = featureUse(features, { rows: [receipt("one", ["helper"], 100, 2),
    receipt("two", ["other"], 9, 10)], missing: [] });
  const first = key => sortFeatureUse(report.features, key)[0].feature.id;
  assert.deepEqual(["cost", "tokens", "sessions", "activity"].map(first), ["b", "a", "a", "b"]);
  assert.equal(report.features[0].feature.id, "a");
});
