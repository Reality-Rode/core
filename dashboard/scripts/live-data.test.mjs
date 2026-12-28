import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import path from "node:path";
import { setImmediate as nextTurn } from "node:timers/promises";
import test from "node:test";
import liveDataPlugin from "../server/liveDataPlugin.ts";

const currentOrgs = [
  { id: "default", name: "Default", valid: true, path: "private-default-path" },
  { id: "studio", name: "Studio", valid: true, path: "private-studio-path" },
  { id: "invalid", valid: false, error: "private-invalid-error" },
];

function setup(t) {
  t.mock.timers.enable({ apis: ["Date", "setTimeout", "setInterval"], now: 100_000 });
  const calls = [];
  const watchers = new Map();
  const diagnostics = [];
  const childMock = t.mock.method(childProcess, "execFile", (_program, args, options, callback) => {
    const [,, command, ...parameters] = args;
    const child = new EventEmitter();
    const org = parameters[parameters.indexOf("--org") + 1];
    const dest = parameters[parameters.indexOf("--out") + 1];
    const call = { command, org, dest, options, pending: true };
    calls.push(call);
    call.finish = (error = null, stdout = "") => {
      assert.ok(call.pending, "each child completes once");
      call.pending = false;
      callback(error, stdout);
      child.emit("close");
    };
    child.kill = (signal) => {
      assert.equal(signal, "SIGKILL");
      call.killed = true;
      call.finish(new Error("private cancellation details"));
    };
    return child;
  });
  syncBuiltinESMExports();
  const watchMock = t.mock.method(fs, "watch", (dir, _options, listener) => {
    const watcher = new EventEmitter();
    watcher.close = () => { watcher.closed = true; };
    watchers.set(path.basename(dir), { watcher, listener });
    return watcher;
  });
  const logMock = t.mock.method(console, "warn", (message) => diagnostics.push(message));

  const server = new EventEmitter();
  const plugin = liveDataPlugin();
  let middleware;
  plugin.configureServer({ httpServer: server, middlewares: { use(handler) { middleware = handler; } } });
  t.after(async () => {
    server.emit("close");
    await nextTurn();
    childMock.mock.restore();
    watchMock.mock.restore();
    logMock.mock.restore();
    syncBuiltinESMExports();
  });
  calls.find((call) => call.command === "pipeline.pricing").finish();

  return {
    calls,
    diagnostics,
    watcher: (dir) => watchers.get(dir).watcher,
    event: (dir, file, event = "change") => watchers.get(dir).listener(event, file),
    tick: (elapsed) => t.mock.timers.tick(elapsed),
    exports: (org) => calls.filter((call) => call.command === "pipeline.export_ui" && call.org === org),
    lists: () => calls.filter((call) => call.command === "pipeline.orgs"),
    request: (url, headers = { host: "127.0.0.1:5173" }) => new Promise((resolve, reject) => {
      const res = {
        statusCode: 200,
        headers: {},
        setHeader(key, value) { this.headers[key] = value; },
        end(body) { resolve({ status: this.statusCode, text: String(body ?? ""), headers: this.headers }); },
      };
      middleware({ method: "GET", url, headers }, res, () => resolve({ status: "next" })).catch(reject);
    }),
    close: () => plugin.closeBundle(),
  };
}

function writeFiles(call, revision, { metrics = true } = {}) {
  if (metrics) fs.writeFileSync(path.join(call.dest, "metrics.json"), JSON.stringify({ revision }));
  fs.writeFileSync(path.join(call.dest, "knowledge.json"), JSON.stringify({ revision }));
  fs.appendFileSync(path.join(call.dest, "history.jsonl"), JSON.stringify(revision) + "\n");
}

const revision = async (response) => {
  const result = await response;
  assert.equal(result.status, 200);
  assert.equal(result.headers["Cache-Control"], "no-store");
  return JSON.parse(result.text).revision;
};

test("default prewarm serves legacy and scoped bursts while the shared org list runs", async (t) => {
  const app = setup(t);
  const api = [app.request("/api/orgs"), app.request("/api/orgs?again")];
  const legacy = app.request("/data/metrics.json");
  const scoped = Array.from({ length: 20 }, () => app.request("/data/orgs/default/metrics.json"));
  assert.equal(app.lists().length, 1);
  const [prewarm] = app.exports("default");
  assert.equal(app.exports("default").length, 1);
  writeFiles(prewarm, "default");
  prewarm.finish();
  assert.deepEqual(await Promise.all([legacy, ...scoped].map(revision)), Array(21).fill("default"));
  assert.equal(app.lists()[0].pending, true);
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  const expected = [{ id: "default", name: "Default" }, { id: "studio", name: "Studio" }];
  for (const result of await Promise.all([...api, app.request("/api/orgs")])) {
    assert.deepEqual(JSON.parse(result.text), expected);
  }
  assert.equal(app.lists().length, 1);
});

test("telemetry bursts trigger one background export and preserve atomic snapshots and history", async (t) => {
  const app = setup(t);
  const [initial] = app.exports("default");
  writeFiles(initial, "one");
  initial.finish();
  await nextTurn();
  app.tick(1200);
  for (let i = 0; i < 10; i += 1) app.event("data", "sessions.jsonl");
  app.tick(399);
  assert.equal(app.exports("default").length, 1);
  app.tick(1);
  const refresh = app.exports("default")[1];
  assert.notEqual(refresh.dest, initial.dest);
  writeFiles(refresh, "two", { metrics: false });
  for (let i = 0; i < 10; i += 1) app.event("traces", "events.jsonl");
  assert.equal(await revision(app.request("/data/orgs/default/metrics.json")), "one");
  assert.equal(await revision(app.request("/data/orgs/default/knowledge.json")), "one");
  assert.equal((await app.request("/data/orgs/default/history.jsonl")).text, '"one"\n');
  assert.equal(app.exports("default").length, 2);
  refresh.finish();
  await nextTurn();
  assert.equal(await revision(app.request("/data/orgs/default/knowledge.json")), "two");
  assert.equal((await app.request("/data/orgs/default/metrics.json")).status, 404);
  assert.equal((await app.request("/data/metrics.json")).status, 404);
  assert.equal((await app.request("/data/static.json")).status, "next");
  assert.equal((await app.request("/data/orgs/default/history.jsonl")).text, '"one"\n"two"\n');
  assert.equal(fs.existsSync(initial.dest), false);
  app.tick(1000);
  assert.equal(app.exports("default").length, 3, "writes during export queue one follow-up");
});

test("TTL refresh covers external telemetry, failure keeps recent data, and stale age is bounded", async (t) => {
  const app = setup(t);
  const [initial] = app.exports("default");
  writeFiles(initial, "initial");
  initial.finish();
  await nextTurn();
  app.tick(5001);
  assert.equal(await revision(app.request("/data/orgs/default/metrics.json")), "initial");
  const refresh = app.exports("default")[1];
  fs.writeFileSync(path.join(refresh.dest, "metrics.json"), '{"revision":');
  refresh.finish(new Error("private exporter error"));
  await nextTurn();
  assert.equal(await revision(app.request("/data/orgs/default/metrics.json")), "initial");
  assert.deepEqual(app.diagnostics, ["[rr-live-data] export_failed org=default"]);
  assert.equal(fs.existsSync(refresh.dest), false);

  app.tick(55_000);
  const scopedExpired = app.request("/data/orgs/default/metrics.json");
  const legacyExpired = app.request("/data/metrics.json");
  const attempt = app.exports("default")[2];
  assert.equal(attempt.options.timeout, 30_000);
  assert.equal(attempt.options.killSignal, "SIGKILL");
  attempt.finish(new Error("private timeout details"));
  for (const result of await Promise.all([scopedExpired, legacyExpired])) {
    assert.equal(result.status, 503);
    assert.deepEqual(JSON.parse(result.text), {
      error: "organization_data_changed_during_export", code: "export_invalidated_during_request",
    });
  }
});

test("hard invalidation during prewarm serves the post-edit generation", async (t) => {
  const app = setup(t);
  const [prewarm] = app.exports("default");
  const beforeEdit = app.request("/data/orgs/default/knowledge.json");
  app.event("knowledge", "notes/new.md");
  const afterEdit = app.request("/data/orgs/default/knowledge.json");
  writeFiles(prewarm, "before");
  prewarm.finish();
  await nextTurn();
  const updated = app.exports("default")[1];
  assert.equal(app.exports("default").length, 2);
  assert.equal(fs.existsSync(prewarm.dest), false);
  writeFiles(updated, "after");
  updated.finish();
  assert.equal(await revision(beforeEdit), "after");
  assert.equal(await revision(afterEdit), "after");
  assert.equal((await app.request("/data/orgs/default/history.jsonl")).text, '"after"\n');
});

test("named exports require validation, isolate telemetry and history, and revalidate on org config changes", async (t) => {
  const app = setup(t);
  const [initial] = app.exports("default");
  writeFiles(initial, "default");
  initial.finish();
  const studio = app.request("/data/orgs/studio/metrics.json");
  const invalid = app.request("/data/orgs/invalid/metrics.json");
  assert.equal(app.exports("studio").length, 0);
  assert.equal(app.lists().length, 1);
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  assert.equal((await invalid).status, 404);
  const [named] = app.exports("studio");
  writeFiles(named, "studio");
  named.finish();
  assert.equal(await revision(studio), "studio");
  assert.equal((await app.request("/data/orgs/studio/history.jsonl")).text, '"studio"\n');
  assert.equal((await app.request("/data/orgs/default/history.jsonl")).text, '"default"\n');

  app.tick(1200);
  app.event("orgs", "studio\\data\\role-sessions\\session.json");
  app.tick(400);
  assert.equal(app.lists().length, 1);
  assert.equal(app.exports("studio").length, 2);
  assert.equal(app.exports("default").length, 1);
  assert.equal(await revision(app.request("/data/orgs/studio/metrics.json")), "studio");

  app.event("orgs", "studio/org.yaml");
  const renamed = app.request("/api/orgs");
  const removed = app.request("/data/orgs/studio/metrics.json");
  assert.equal(app.lists().length, 2);
  app.lists()[1].finish(null, JSON.stringify(currentOrgs.slice(0, 1)));
  assert.deepEqual(JSON.parse((await renamed).text), [{ id: "default", name: "Default" }]);
  assert.equal((await removed).status, 404);
  assert.equal(app.exports("studio").length, 2);
});

test("guards precede subprocess work, list failure is sanitized, and shutdown stops child work", async (t) => {
  const app = setup(t);
  const pricing = app.calls.find((call) => call.command === "pipeline.pricing");
  assert.equal(pricing.options.timeout, 60_000);
  assert.equal(pricing.options.killSignal, "SIGKILL");
  for (const [url, headers, status] of [
    ["/api/orgs", { host: "external.example" }, 403],
    ["/data/orgs/studio/metrics.json", { host: "localhost", origin: "http://external.example" }, 403],
    ["/data/metrics.json", { host: "localhost", origin: "^ malformed" }, 403],
    ["/data/history.jsonl", { host: "external.example" }, 403],
    ["/data/history.jsonl", { host: "localhost", origin: "http://external.example" }, 403],
    ["/data/history.jsonl", { host: "localhost", origin: "http://127.0.0.1" }, "next"],
    ["/data/orgs/studio/a%2fmetrics.json", { host: "localhost" }, 404],
  ]) {
    assert.equal((await app.request(url, headers)).status, status);
  }
  assert.equal(app.lists().length, 0);
  const list = app.request("/api/orgs");
  assert.equal(app.lists()[0].options.timeout, 10_000);
  app.lists()[0].finish(new Error("private subprocess stderr"));
  const result = await list;
  assert.equal(result.status, 503);
  assert.deepEqual(JSON.parse(result.text), {
    error: "organization_data_unavailable", code: "organization_list_failed",
  });
  assert.deepEqual(app.diagnostics, ["[rr-live-data] organization_list_failed"]);

  const pending = app.request("/api/orgs");
  const exportRoot = path.dirname(app.exports("default")[0].dest);
  app.close();
  await pending;
  await nextTurn();
  assert.equal(app.exports("default")[0].killed, true);
  assert.equal(app.lists()[1].killed, true);
  assert.equal(app.watcher("data").closed, true);
  assert.equal(fs.existsSync(exportRoot), false);
});
