import assert from "node:assert/strict";
import { test } from "node:test";
import {
  actionLink, createNeedsPoller, itemTitle, kindWords, MENU_POLL_MS, moreWords, NO_MAYBE, nothingWaiting, quietWords, reasonWords, splitUnavailable, tabLabel, uncheckedWords,
  waitingItems, waitWords, withWaiting,
} from "../src/lib/needsYou.ts";
import { featureStatus, groupBoard, POLL_MS, READING_MS, sortFeatures } from "../src/lib/projectBoard.ts";
import { watchdogAlertKey } from "../src/lib/watchdog.ts";

const NOW = Date.parse("2026-12-30T12:00:00Z");
const ago = minutes => new Date(NOW - minutes * 60_000).toISOString();
const base = (id, extra) => ({ id, title: id, reason: "", action: "", since: ago(10), feature: null, ...extra });
const stop = (id, extra = {}) => base(id, {
  kind: "stop", session_id: `s-${id}`, workflow_id: "feature-delivery", role_id: "role-implementer", team_id: null,
  verdict: "reset_or_compact", completed: false, acknowledged: false, context_tokens: 160000, token_warn: 1,
  token_limit: 2, updated_at: ago(1), ...extra,
});
const run = (id, extra = {}) => base(id, { kind: "run", run_id: `r-${id}`, workflow_id: "feature-delivery", status: "running", ...extra });
const proposal = (id, extra = {}) => base(id, { kind: "proposal", proposal_id: `p-${id}`, ...extra });
const chat = (id, extra = {}) => base(id, { kind: "chat", wait: "question", app: "Claude Code", session_id: `s-${id}`, ...extra });
const feature = (id, extra = {}) => ({
  id, project_id: "p1", name: id, named: false, sessions: 1, managed_runs: 0, last_activity: ago(60),
  last_result: null, attention: null, sent_back_at: null, role_id: null, done_at: null, merged: [], ...extra,
});
const none = new Set();
const ids = items => items.map(item => item.id);
const needs = (extra = {}) => ({ items: [], maybe: NO_MAYBE, checked: true, unavailable: [], featuresUnknown: false, error: null, missing: false, reading: null, ...extra });

test("the longest wait leads and unrecorded waits come last", () => {
  const items = [proposal("unknown", { since: null }), run("new", { since: ago(1) }), stop("old", { since: ago(500) }),
    proposal("bad", { since: "not a time" })];
  assert.deepEqual(ids(waitingItems(items, none)), ["old", "new", "bad", "unknown"]);
  assert.equal(waitWords(items[0], NOW), "Wait time not recorded");
  assert.equal(waitWords(items[3], NOW), "Wait time not recorded");
  assert.equal(waitWords(items[2], NOW), "Waiting for 8 hours");
});

test("stops follow the shield: dismissed, closed, acknowledged and warning rows are left out", () => {
  const dismissed = stop("dismissed");
  const items = [stop("open"), dismissed, stop("closed", { completed: true }), stop("cancelled", { cancelled: true }),
    stop("acknowledged", { verdict: "ok", acknowledged: true }), stop("warning", { verdict: "warn" })];
  const keys = new Set([watchdogAlertKey(dismissed)]);
  assert.deepEqual(ids(waitingItems(items, keys)), ["open"]);
  // A later stop of the same session is a new alert.
  assert.deepEqual(ids(waitingItems([{ ...dismissed, updated_at: ago(0) }], keys)), ["dismissed"]);
});

test("a feature's status uses the listed items, above needs attention but not above done", () => {
  const walls = { feature: { id: "walls", name: "walls" } };
  const hidden = stop("hidden", { feature: { id: "camera", name: "camera" } });
  const items = waitingItems([stop("a", walls), run("b", walls), hidden, proposal("c"),
    run("d", { feature: { id: "done", name: "done" } })], new Set([watchdogAlertKey(hidden)]));
  const features = withWaiting([feature("camera", { attention: "failed" }), feature("walls", { attention: "failed" }),
    feature("done", { done_at: ago(5) })], items);
  const statuses = Object.fromEntries(features.map(item => [item.id, featureStatus(item, NOW)]));
  assert.deepEqual([statuses.walls.key, statuses.walls.label, statuses.walls.note], ["needs", "Needs you", "2 items waiting for you"]);
  assert.equal(statuses.camera.key, "attention");
  assert.deepEqual([statuses.done.key, statuses.done.note], ["done", "1 item waiting for you"]);
  assert.deepEqual(ids(sortFeatures(features, NOW)), ["walls", "camera", "done"]);
});

test("projects that need you lead those needing attention", () => {
  const project = id => ({ id, name: id, named: false, unsorted: 0, unsorted_last_activity: null });
  const board = { version: "1", revision: 1, projects: ["Quiet", "Failed", "Waiting"].map(project), features: [
    feature("q", { project_id: "Quiet", last_activity: ago(1) }),
    feature("f", { project_id: "Failed", attention: "failed" }),
    feature("w", { project_id: "Waiting", last_activity: ago(900), waiting: 1 }),
  ] };
  assert.deepEqual(groupBoard(board, NOW, { query: "", status: "all" }).map(group => group.project.id), ["Waiting", "Failed", "Quiet"]);
  assert.deepEqual(groupBoard(board, NOW, { query: "", status: "needs" }).map(group => group.project.id), ["Waiting"]);
});

test("each kind links to where the owner acts", () => {
  assert.equal(actionLink(stop("a")).to, "/studio?watchdog=open");
  assert.equal(actionLink(run("a", { run_id: "r 1&x" })).to, "/workflow?view=runs&run=r+1%26x");
  assert.equal(actionLink(run("a", { run_id: null })).to, "/workflow?view=runs");
  assert.equal(actionLink(proposal("a")).to, "/studio?tab=proposals&proposal=p-a");
  assert.deepEqual([kindWords(run("a", { status: "paused" })), kindWords(run("a"))], ["Run paused", "Run needs attention"]);
  assert.equal(itemTitle(stop("a", { title: "Castle walls" })), "Castle walls");
  assert.equal(reasonWords(stop("a", { reason: "context tokens reached reset limit (150000)" })),
    "The conversation got too long. It passed the limit of 150,000 tokens.");
  assert.equal(reasonWords(stop("a", { reason: "same call repeated" })), "same call repeated");
});

test("only a complete check says nothing is waiting", () => {
  assert.equal(nothingWaiting(needs()), true);
  for (const partial of [{ checked: false }, { missing: true, checked: false }, { error: "x" }, { unavailable: ["runs"] },
    { reading: { done: 1, total: 2 } },
    { items: [run("a")] }]) assert.equal(nothingWaiting(needs(partial)), false);
  assert.equal(tabLabel(needs()), "Needs you (0)");
  assert.equal(tabLabel(needs({ checked: false })), "Needs you");
  assert.equal(tabLabel(needs({ unavailable: ["runs"] })), "Needs you (not fully checked)");
  assert.equal(tabLabel(needs({ items: [run("a")], error: "x" })), "Needs you (1, not fully checked)");
  assert.equal(uncheckedWords(["stops", "runs"]),
    "Could not check sessions told to stop or managed runs. More may be waiting for you.");
});

test("an unreadable board hides features but leaves the list complete", () => {
  const boardOnly = splitUnavailable(["board"]);
  assert.deepEqual(boardOnly, { unavailable: [], featuresUnknown: true });
  assert.equal(tabLabel(needs({ ...boardOnly, items: [run("a")] })), "Needs you (1)");
  assert.equal(nothingWaiting(needs(boardOnly)), true);
  const both = splitUnavailable(["runs", "board"]);
  assert.deepEqual(both, { unavailable: ["runs"], featuresUnknown: true });
  assert.equal(nothingWaiting(needs(both)), false);
  assert.equal(uncheckedWords(both.unavailable), "Could not check managed runs. More may be waiting for you.");
  assert.equal(splitUnavailable([]).featuresUnknown, false);
});

test("a confirmed chat is listed, counted and named, without a link", () => {
  const walls = { feature: { id: "walls", name: "walls" } };
  const items = waitingItems([run("new", { since: ago(1) }), chat("old", { since: ago(125), ...walls })], none);
  assert.deepEqual(ids(items), ["old", "new"]);
  assert.equal(waitWords(items[0], NOW), "Waiting for 2 hours");
  assert.equal(itemTitle(items[0]), "old");
  assert.equal(actionLink(items[0]), null);
  assert.deepEqual(["permission", "form", "question", "idle", "turn_ended"].map(wait => kindWords(chat("a", { wait }))),
    ["Permission prompt", "Open form", "Question for you", "May be waiting", "May be waiting"]);
  assert.equal(tabLabel(needs({ items })), "Needs you (2)");
  assert.equal(featureStatus(withWaiting([feature("walls")], items)[0], NOW).key, "needs");
});

test("chats that may be waiting are never counted and never said to be waiting", () => {
  const maybe = { items: [chat("a", { wait: "idle", since: ago(120) }), chat("b", { wait: "permission", since: null })], total: 2 };
  assert.equal(nothingWaiting(needs({ maybe })), true);
  assert.equal(tabLabel(needs({ maybe })), "Needs you (0)");
  assert.deepEqual(maybe.items.map(item => quietWords(item, NOW)), ["No activity seen for 2 hours", "Time not recorded"]);
  assert.equal(moreWords(maybe), "");
  assert.equal(moreWords({ ...maybe, total: 34 }), "Showing the newest 2 of 34 chats.");
});

test("chats that could not be checked are named", () => {
  assert.equal(uncheckedWords(["chats"]), "Could not check waiting chats. More may be waiting for you.");
  assert.equal(nothingWaiting(needs(splitUnavailable(["chats"]))), false);
  assert.equal(tabLabel(needs(splitUnavailable(["chats"]))), "Needs you (not fully checked)");
});

const settle = () => new Promise(resolve => setImmediate(resolve));
function harness(t, replies, interval = MENU_POLL_MS) {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const calls = [];
  const states = [];
  const page = { visible: true };
  const poller = createNeedsPoller({
    url: "/needs", interval, isVisible: () => page.visible, onChange: state => states.push(state),
    request: async (url, init) => { calls.push(init); return replies.shift()?.() ?? new Response(null, { status: 304 }); },
  });
  t.after(() => poller.stop());
  return { poller, calls, states, page, tick: async ms => { t.mock.timers.tick(ms); await settle(); } };
}
const json = (version, items = [], unavailable = []) => () => new Response(JSON.stringify({ ok: true, version, items, unavailable }),
  { headers: { "Content-Type": "application/json", ETag: `"${version}"` } });

test("the menu asks at most every 30 seconds, even when the tab is shown again", async t => {
  const { poller, calls, states, page, tick } = harness(t, [json("v1", [run("a")])]);
  poller.start();
  await settle();
  await tick(10_000);
  page.visible = false;
  poller.visibilityChanged();
  page.visible = true;
  poller.visibilityChanged();
  await tick(19_999);
  assert.equal(calls.length, 1);
  await tick(1);
  assert.equal(calls.length, 2);
  assert.equal(calls[1].headers["If-None-Match"], '"v1"');
  assert.equal(states.length, 1);
});

test("the Projects page asks more often and leaving it slows the check down", async t => {
  const { poller, calls, tick } = harness(t, [json("v1")]);
  poller.start();
  await settle();
  await tick(10_000);
  poller.setInterval(POLL_MS);
  await settle();
  assert.equal(calls.length, 2);
  await tick(POLL_MS);
  assert.equal(calls.length, 3);
  poller.setInterval(MENU_POLL_MS);
  await tick(MENU_POLL_MS - 1);
  assert.equal(calls.length, 3);
  await tick(1);
  assert.equal(calls.length, 4);
});

test("a server without the list is asked once and is not reported as empty", async t => {
  for (const reply of [() => new Response("<!doctype html>", { headers: { "Content-Type": "text/html" } }),
    () => new Response("", { status: 404 })]) {
    await t.test("missing", async sub => {
      const { poller, calls, states, page, tick } = harness(sub, [reply]);
      poller.start();
      await settle();
      assert.deepEqual([states.at(-1).missing, states.at(-1).reply], [true, null]);
      await tick(120_000);
      page.visible = false;
      poller.visibilityChanged();
      page.visible = true;
      poller.visibilityChanged();
      await settle();
      assert.equal(calls.length, 1);
    });
  }
});

test("progress is asked again at once and is never an empty list", async t => {
  const reading = done => () => new Response(JSON.stringify({ reading: { done, total: 9 } }), { headers: { "Content-Type": "application/json" } });
  const { poller, calls, states, page, tick } = harness(t, [reading(2), reading(5), json("v1", [run("a")]), reading(3),
    () => new Response("", { status: 404 })]);
  poller.start();
  await settle();
  assert.deepEqual([states.at(-1).reply, states.at(-1).reading], [null, { done: 2, total: 9 }]);
  // Showing the tab again does not fall back to the menu's long interval.
  page.visible = false;
  poller.visibilityChanged();
  page.visible = true;
  poller.visibilityChanged();
  await tick(READING_MS);
  assert.deepEqual([states.at(-1).reply, states.at(-1).reading], [null, { done: 5, total: 9 }]);
  await tick(READING_MS);
  assert.deepEqual([ids(states.at(-1).reply.items), states.at(-1).reading], [["a"], null]);
  assert.equal(calls[2].headers["If-None-Match"], undefined);
  await tick(MENU_POLL_MS - 1);
  assert.equal(calls.length, 3, "back to the ordinary interval");
  // A restarted service reads again: the list stays, and its later 404 is not a static copy.
  await tick(1);
  assert.deepEqual([ids(states.at(-1).reply.items), states.at(-1).reading], [["a"], { done: 3, total: 9 }]);
  await tick(READING_MS);
  assert.deepEqual([states.at(-1).missing, states.at(-1).reading], [false, null]);
  assert.match(states.at(-1).error, /404/);
});

test("a reply is accepted with or without chats that may be waiting, but not with a broken list of them", async t => {
  const reply = (version, extra) => () => new Response(JSON.stringify({ version, items: [], unavailable: [], ...extra }),
    { headers: { "Content-Type": "application/json" } });
  const maybe = { items: [chat("a", { wait: "idle" })], total: 1 };
  const { poller, states, tick } = harness(t, [reply("v1"), reply("v2", { maybe }), reply("v3", { maybe: {} })]);
  poller.start();
  await settle();
  assert.deepEqual([states.at(-1).error, states.at(-1).reply.maybe], [null, undefined]);
  await tick(MENU_POLL_MS);
  assert.deepEqual(states.at(-1).reply.maybe, maybe);
  await tick(MENU_POLL_MS);
  assert.match(states.at(-1).error, /could not be read/);
  assert.deepEqual(states.at(-1).reply.maybe, maybe);
});

test("a failed or invalid reply keeps the last list and says so", async t => {
  const { poller, states, tick } = harness(t, [json("v1", [run("a")], ["stops"]), () => new Response("{}", { status: 503 }),
    () => new Response("{}", { headers: { "Content-Type": "application/json" } })]);
  poller.start();
  await settle();
  for (const pattern of [/503/, /could not be read/]) {
    await tick(MENU_POLL_MS);
    assert.match(states.at(-1).error, pattern);
    assert.deepEqual([ids(states.at(-1).reply.items), states.at(-1).reply.unavailable], [["a"], ["stops"]]);
  }
});
