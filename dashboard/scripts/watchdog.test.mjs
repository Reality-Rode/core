import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough } from "node:stream";
import test from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";
import { liveOrganizationRegistries } from "../server/liveDataPlugin.ts";
import {
  dismissWatchdogAlerts, parseWatchdogDismissals, parseWatchdogLimits, scopeWatchdog,
  triageWatchdogAlerts, undoWatchdogDismissals, watchdogAlertKey, watchdogSessions,
} from "../src/lib/watchdog.ts";

const draft = { token_warn: "100000", token_limit: "150000", cadence_turns: "5" };

test("Watchdog accepts only ordered whole token limits and supported cadences", () => {
  assert.deepEqual(parseWatchdogLimits(draft), { token_warn: 100000, token_limit: 150000, cadence_turns: 5 });
  for (const invalid of [
    { token_warn: "" }, { token_warn: "0" }, { token_warn: "1e4" }, { token_warn: "1.5" },
    { token_warn: "150000" }, { token_limit: "99999" }, { token_limit: "1000001" },
    { cadence_turns: "4" }, { cadence_turns: "11" }, { cadence_turns: "5.1" },
  ]) assert.equal(typeof parseWatchdogLimits({ ...draft, ...invalid }), "string");
  assert.deepEqual(parseWatchdogLimits({ ...draft, token_limit: "1000000", cadence_turns: "10" }),
    { token_warn: 100000, token_limit: 1000000, cadence_turns: 10 });
});

const key = { workflow_id: "delivery", role_id: "role-implementer" };
const session = (session_id, verdict = "ok", extra) => ({
  ...key, session_id, verdict, updated_at: "2026-12-29T12:00:00Z", completed: false, ...extra,
});

test("severity filters leave counts, reset acknowledgements and healthy sessions intact", () => {
  const warning = session("warning", "warn");
  const stop = session("stop", "reset_or_compact");
  const ack = session("ack", "ok", { acknowledged: true });
  const healthy = session("healthy");
  const rows = [stop, warning, ack, healthy];
  for (const selected of [[stop, warning], [warning], [stop], []]) {
    const visible = new Set(selected.map(row => row.verdict));
    const result = triageWatchdogAlerts(rows, visible, new Set());
    assert.deepEqual(result.alerts, [...selected, ack]);
    assert.deepEqual(result.otherSessions, [healthy]);
    assert.equal(result.warnings, 1);
    assert.equal(result.stops, 1);
  }
});

test("dismissals survive refresh, stay restorable under filters and apply only to the same check", () => {
  const visible = new Set(["warn", "reset_or_compact"]);
  const warning = session("a", "warn", { team_id: "studio" });
  const stop = session("b", "reset_or_compact");
  const saved = JSON.stringify([stop, warning].map(watchdogAlertKey));
  const dismissed = parseWatchdogDismissals(saved);
  const refreshed = triageWatchdogAlerts([{ ...stop }, { ...warning }], new Set(), dismissed);
  assert.deepEqual(refreshed.dismissedAlerts, [stop, warning]);
  assert.deepEqual([refreshed.stops, refreshed.warnings], [0, 0]);
  assert.deepEqual(triageWatchdogAlerts([stop, warning], visible, dismissed).alerts, []);
  dismissed.delete(watchdogAlertKey(stop));
  const restored = triageWatchdogAlerts([stop, warning], visible, dismissed);
  assert.deepEqual(restored.alerts, [stop]);
  assert.equal(restored.stops, 1);
  for (const change of [
    { updated_at: "2026-12-29T12:01:00Z" }, { verdict: "reset_or_compact" },
    { team_id: "other" }, { session_id: "new" },
  ]) {
    const fresh = { ...warning, ...change };
    assert.deepEqual(triageWatchdogAlerts([fresh], visible, dismissed).alerts, [fresh]);
  }
});

test("Dismiss all includes filtered alerts and leaves other teams, history and acknowledgements alone", () => {
  const warning = session("warning", "warn", { team_id: "studio" });
  const stop = session("stop", "reset_or_compact", { team_id: "studio" });
  const ack = session("ack", "ok", { team_id: "studio", acknowledged: true });
  const outside = session("outside", "warn", { team_id: "other" });
  const completed = session("old", "reset_or_compact", { team_id: "studio", completed: true });
  const scoped = scopeWatchdog({ ok: true, profiles: [], sessions: [warning, stop, ack, outside, completed] }, "studio");
  const { current, history } = watchdogSessions(scoped.sessions);
  const stopsOnly = new Set(["reset_or_compact"]);
  assert.deepEqual(triageWatchdogAlerts(current, stopsOnly, new Set()).alerts, [stop, ack]);
  const batch = dismissWatchdogAlerts(current, new Set());
  assert.deepEqual(batch.dismissed, new Set([warning, stop].map(watchdogAlertKey)));
  const result = triageWatchdogAlerts(current, stopsOnly, batch.dismissed);
  assert.deepEqual([result.stops, result.warnings], [0, 0]);
  assert.deepEqual(result.alerts, [ack]);
  assert.deepEqual(history, [completed]);
  assert.deepEqual(dismissWatchdogAlerts(current, batch.dismissed).added, []);
  const fresh = { ...stop, updated_at: "2026-12-29T13:00:00Z" };
  assert.deepEqual(triageWatchdogAlerts([fresh], stopsOnly, batch.dismissed).alerts, [fresh]);
});

test("Undo restores only the last batch and preserves earlier and later dismissals", () => {
  const first = session("first", "warn");
  const second = session("second", "reset_or_compact");
  const before = new Set([watchdogAlertKey(first)]);
  const batch = dismissWatchdogAlerts([first, second], before);
  assert.deepEqual(batch.added, [watchdogAlertKey(second)]);
  assert.equal(before.size, 1);
  const later = watchdogAlertKey(session("later", "warn"));
  const latest = new Set([...batch.dismissed, later]);
  assert.deepEqual(undoWatchdogDismissals(latest, batch.added), new Set([...before, later]));
  assert.equal(latest.size, 3);
  assert.deepEqual(dismissWatchdogAlerts([], before), { dismissed: before, added: [] });
});

test("missing or malformed browser data cannot suppress Watchdog alerts", () => {
  for (const value of [null, "{", "null", "{}", "[null,42,{}]"]) {
    assert.equal(parseWatchdogDismissals(value).size, 0);
  }
});

test("Watchdog team scope uses live membership for settings and recorded ownership for sessions", () => {
  const outside = { ...key, workflow_id: "another" };
  const snapshot = {
    ok: true,
    profiles: [key, outside, { ...key, role_id: "role-planner" }],
    sessions: [session("legacy"), session("assigned", "warn", { team_id: "studio" }),
      session("sibling", "reset_or_compact", { team_id: "other-team" }),
      session("other-flow", "ok", { ...outside, team_id: "studio", completed: true })],
  };
  const team = { workflows: [{ id: "delivery" }], roles: [{ id: "role-implementer" }] };
  const scoped = scopeWatchdog(snapshot, "studio", team);
  assert.deepEqual(scoped.profiles, [key]);
  assert.deepEqual(scoped.sessions.map(row => row.session_id), ["assigned", "other-flow"]);
  assert.deepEqual(scopeWatchdog(snapshot, "studio").profiles, []);
  assert.equal(scopeWatchdog(snapshot), snapshot);
});

test("Watchdog orders active stops ahead of warnings and keeps completed stops historical", () => {
  const rows = [
    session("ok"), session("warn", "warn"), session("stop", "reset_or_compact"),
    session("older", "warn", { updated_at: "2026-12-28T12:00:00Z" }),
    session("history", "reset_or_compact", { completed: true }),
  ];
  const { current, history } = watchdogSessions(rows);
  assert.deepEqual(current.map(row => row.session_id), ["stop", "warn", "older", "ok"]);
  assert.deepEqual(history.map(row => row.session_id), ["history"]);
});

test("cancelled sessions appear only in Watchdog history and cannot be dismissed as active alerts", () => {
  const cancelled = session("cancelled", "reset_or_compact", { cancelled: true });
  const currentWarning = session("current", "warn");
  const rows = [cancelled, currentWarning];
  const { current, history, previous } = watchdogSessions(rows);
  assert.deepEqual(current, [currentWarning]);
  assert.deepEqual(history, [cancelled]);
  assert.deepEqual(previous, []);
  const alerts = triageWatchdogAlerts(current, new Set(["warn", "reset_or_compact"]), new Set());
  assert.deepEqual([alerts.stops, alerts.warnings], [0, 1]);
  assert.deepEqual(dismissWatchdogAlerts(rows, new Set()).added, [watchdogAlertKey(currentWarning)]);
});

test("Watchdog separates warnings made obsolete by a raised token threshold", () => {
  const profile = { ...key, token_warn: 150000, token_limit: 200000, cadence_turns: 5, overridden: true };
  const pureWarning = (id, context_tokens, extra = {}) => session(id, "warn", {
    token_warn: 100000, token_limit: 150000, context_tokens,
    reason: "context tokens reached warning threshold (100000)", ...extra,
  });
  const rows = [
    pureWarning("previous", 120000),
    pureWarning("at-new-threshold", 150000),
    pureWarning("unknown", null),
    pureWarning("mixed", 120000, { reason: "context tokens reached warning threshold (100000); session contains forked or inherited history" }),
    pureWarning("wrong-profile", 120000, { role_id: "role-planner" }),
    session("stop", "reset_or_compact", { token_warn: 100000, token_limit: 150000, context_tokens: 120000,
      reason: "context tokens reached reset limit (150000)" }),
    pureWarning("completed", 120000, { completed: true }),
  ];
  const result = watchdogSessions(rows, [profile]);
  assert.deepEqual(result.previous.map(row => row.session_id), ["previous"]);
  assert.deepEqual(result.current.map(row => row.session_id), [
    "stop", "at-new-threshold", "unknown", "mixed", "wrong-profile",
  ]);
  assert.deepEqual(result.history.map(row => row.session_id), ["completed"]);
});

test("Watchdog keeps previous warnings visible without a valid raised matching profile", () => {
  const warning = session("warning", "warn", { token_warn: 100000, token_limit: 150000,
    context_tokens: 120000, reason: "context tokens reached warning threshold (100000)" });
  const raised = { ...key, token_warn: 150000, token_limit: 200000, cadence_turns: 5, overridden: true };
  assert.deepEqual(watchdogSessions([warning]).previous, []);
  assert.deepEqual(watchdogSessions([warning], [{ ...raised, invalid: true }]).previous, []);
  assert.deepEqual(watchdogSessions([warning], [{ ...raised, workflow_id: "another" }]).previous, []);
  assert.deepEqual(watchdogSessions([warning], [{ ...raised, token_warn: 100000 }]).previous, []);
});

function localStudio(host = "127.0.0.1") {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host } });
  const tag = plugin.transformIndexHtml("")?.tags?.find(item => item.attrs.name === "rr-author-token");
  let handle;
  const server = { middlewares: { use(handler) { handle = handler; } } };
  liveOrganizationRegistries.set(server, async () => [{ id: "studio", valid: true }]);
  plugin.configureServer(server);
  return async (url, { method = "GET", authorized = true, remoteAddress = "127.0.0.1",
    origin, body, contentType } = {}) => {
    const req = Object.assign(new EventEmitter(), {
      method, url, socket: { remoteAddress },
      headers: {
        host: "127.0.0.1:5173", origin, "content-type": contentType,
        ...(authorized && tag && { authorization: "Bearer " + tag.attrs.content }),
      },
    });
    const res = { setHeader() {}, end(output) { this.json = JSON.parse(output); } };
    req.on("newListener", event => {
      if (event !== "end") return;
      queueMicrotask(() => {
        if (body !== undefined) req.emit("data", Buffer.from(body));
        req.emit("end");
      });
    });
    await handle(req, res, () => assert.fail("request bypassed the authoring boundary"));
    return { status: res.statusCode, json: res.json };
  };
}

const path = "/api/orgs/default/author/watchdog";

test("Watchdog GET and POST require the authenticated local organization route", async () => {
  const invoke = localStudio();
  for (const method of ["GET", "POST"]) {
    assert.equal((await invoke(path, { method, authorized: false })).status, 401);
    assert.equal((await invoke(path, { method, origin: "https://other.invalid" })).status, 403);
    assert.equal((await invoke(path, { method, remoteAddress: "192.0.2.1" })).status, 403);
    assert.equal((await localStudio("0.0.0.0")(path, { method })).status, 403);
    assert.equal((await invoke("/api/author/watchdog", { method })).status, 404);
  }
  assert.equal((await invoke(path, { method: "DELETE" })).status, 404);
  assert.equal((await invoke("/api/orgs/missing/author/watchdog")).status, 404);
});

test("Watchdog mutation rejects non-object, malformed, oversized, and non-JSON bodies", async () => {
  const invoke = localStudio();
  const json = { method: "POST", contentType: "application/json" };
  assert.equal((await invoke(path, { method: "POST", body: "{}" })).status, 415);
  for (const body of ["[", "[{}]", "null", "true"]) {
    assert.equal((await invoke(path, { ...json, body })).status, 400);
  }
  assert.equal((await invoke(path, { ...json, body: " ".repeat(4097) })).status, 413);
});

test("Watchdog reads and saves only through the selected organization's Python command", async t => {
  const calls = [];
  const mockedSpawn = t.mock.method(childProcess, "spawn", (_exe, args) => {
    const child = Object.assign(new EventEmitter(), {
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(),
    });
    let body = "";
    child.stdin.on("data", bytes => { body += bytes; });
    child.stdin.on("end", () => {
      calls.push({ args, body });
      child.stdout.write(JSON.stringify(args[2] === "pipeline.orgs" ? [{ id: "studio", valid: true }]
        : { ok: true, profiles: [], sessions: [] }));
      child.emit("close", 0);
    });
    return child;
  });
  syncBuiltinESMExports();
  t.after(() => { mockedSpawn.mock.restore(); syncBuiltinESMExports(); });
  const invoke = localStudio();
  const url = "/api/orgs/studio/author/watchdog";
  const body = JSON.stringify({ ...key, reset: true });
  assert.equal((await invoke(url)).status, 200);
  assert.equal((await invoke(url, { method: "POST", contentType: "application/json", body })).status, 200);
  assert.deepEqual(calls.map(call => [call.args[2], ...call.args.slice(-3), call.body]), [
    ["pipeline.watchdog_profiles", "--org", "studio", "show", ""],
    ["pipeline.orgs", "-m", "pipeline.orgs", "list", ""],
    ["pipeline.watchdog_profiles", "--org", "studio", "save", body],
  ]);
});
