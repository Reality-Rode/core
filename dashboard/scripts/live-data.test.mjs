import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import os from "node:os";
import path from "node:path";
import { PassThrough } from "node:stream";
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
  const priority = t.mock.method(os, "setPriority", (pid, priority) => {
    calls.find(call => call.pid === pid)?.priorities.push(priority);
  });
  const childMock = t.mock.method(childProcess, "execFile", (_program, args, options, callback) => {
    const [,, command, ...parameters] = args;
    const child = new EventEmitter();
    const org = parameters[parameters.indexOf("--org") + 1];
    const dest = parameters[parameters.indexOf("--out") + 1];
    child.stdout = new PassThrough();
    child.pid = 1000 + calls.length;
    const call = { command, org, dest, options, parameters, pending: true, pid: child.pid, stdout: child.stdout, priorities: [] };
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
  const workers = [];
  const spawnMock = t.mock.method(childProcess, "spawn", (_program, args, options) => {
    assert.deepEqual(args, ["-B", "-P", "-m", "pipeline.live_catalog"]);
    const child = Object.assign(new EventEmitter(), {
      stdin: new EventEmitter(), stdout: new PassThrough(), stderr: new PassThrough(),
    });
    workers.push(child);
    child.stdin.write = line => {
      const { kind, org } = JSON.parse(line);
      const call = { command: kind, org, pending: true, options, child };
      calls.push(call);
      call.finish = (error = null, stdout = "") => {
        assert.ok(call.pending);
        call.pending = false;
        const frame = error ? { ok: false, error: error.message } : { ok: true, data: JSON.parse(stdout) };
        child.stdout.write(JSON.stringify(frame) + "\n");
      };
    };
    child.kill = signal => {
      assert.equal(signal, "SIGKILL");
      child.killed = true;
      child.stdout.end();
      child.emit("close");
    };
    return child;
  });
  syncBuiltinESMExports();
  const watchMock = t.mock.method(fs, "watch", (dir, _options, listener) => {
    const watcher = new EventEmitter();
    watcher.close = () => { watcher.closed = true; };
    watchers.set(path.basename(dir), { watcher, listener, dir: path.resolve(dir) });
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
    spawnMock.mock.restore();
    watchMock.mock.restore();
    logMock.mock.restore();
    syncBuiltinESMExports();
  });
  calls.find((call) => call.command === "pipeline.pricing").finish();

  return {
    calls,
    diagnostics,
    priorities: () => priority.mock.calls.map(call => call.arguments),
    folder: (dir) => watchers.get(dir).dir,
    watcher: (dir) => watchers.get(dir).watcher,
    event: (dir, file, event = "change") => watchers.get(dir).listener(event, file),
    tick: (elapsed) => t.mock.timers.tick(elapsed),
    exports: (org) => calls.filter((call) =>
      ["pipeline.export_ui", "pipeline.control_reuse"].includes(call.command) && call.org === org),
    workers,
    projections: (kind, org) => calls.filter(call => call.command === kind && call.org === org),
    lists: () => calls.filter((call) => call.command === "orgs"),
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

function writeEconomicsPair(call, label) {
  for (const report of ["usage", "economics"]) {
    fs.writeFileSync(path.join(call.dest, `${report}.json`), JSON.stringify({ revision: `${label} ${report}` }));
  }
}

const revision = async (response) => {
  const result = await response;
  assert.equal(result.status, 200);
  assert.equal(result.headers["Cache-Control"], "no-store");
  return JSON.parse(result.text).revision;
};

test("records outside the checkout are watched there, and a new setting takes effect at once", async (t) => {
  const home = path.resolve("synthetic records", "home");
  let outside = false;
  const read = fs.readFileSync;
  const readMock = t.mock.method(fs, "readFileSync", (file, ...rest) => {
    if (!String(file).endsWith(".records-location.json")) return read(file, ...rest);
    if (!outside) throw new Error("ENOENT");
    return JSON.stringify({ home });
  });
  const app = setup(t);
  t.after(() => readMock.mock.restore());
  const root = path.dirname(app.folder("data"));
  assert.equal(app.folder("orgs"), path.join(root, "orgs"));
  const former = app.watcher("data");
  outside = true;
  app.event(path.basename(root), ".records-location.json", "rename");
  assert.ok(former.closed);
  assert.equal(app.folder("data"), path.join(home, "default", "data"));
  assert.equal(app.folder("orgs"), path.join(home, "orgs"));
  assert.equal(app.folder("knowledge"), path.join(root, "knowledge"));
  await app.close();
});

test("the first default report serves legacy and scoped bursts while the shared org list runs", async (t) => {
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
  void app.request("/data/metrics.json");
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
  void app.request("/data/metrics.json");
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
  assert.equal(attempt.options.timeout, 60_000);
  assert.equal(attempt.options.killSignal, "SIGKILL");
  attempt.finish(Object.assign(new Error("private timeout details"), { killed: true, signal: "SIGKILL", code: null }));
  for (const result of await Promise.all([scopedExpired, legacyExpired])) {
    assert.equal(result.status, 503);
    assert.deepEqual(JSON.parse(result.text), {
      error: "organization_data_unavailable", code: "export_timed_out",
    });
  }
});

test("hard invalidation during the first report serves the post-edit generation", async (t) => {
  const app = setup(t);
  const beforeEdit = app.request("/data/orgs/default/knowledge.json");
  const [prewarm] = app.exports("default");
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

test("successive generation changes exhaust the retry without publishing either result", async (t) => {
  const app = setup(t);
  const request = app.request("/data/economics.json");
  for (let i = 0; i < 2; i += 1) {
    const attempt = app.exports("default")[i];
    app.event("knowledge", "notes/new.md");
    writeEconomicsPair(attempt, "stale");
    attempt.finish();
    await nextTurn();
    assert.equal(fs.existsSync(attempt.dest), false);
  }
  const result = await request;
  assert.equal(result.status, 503);
  assert.deepEqual(JSON.parse(result.text), {
    error: "organization_data_changed_during_export", code: "export_invalidated_during_request",
  });
});

test("named exports require validation, isolate telemetry and history, and revalidate on org config changes", async (t) => {
  const app = setup(t);
  void app.request("/data/metrics.json");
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
  app.tick(9999);
  assert.equal(app.workers[0].killed, undefined);
  app.tick(1);
  assert.equal(app.workers[0].killed, true);
  const result = await list;
  assert.equal(result.status, 503);
  assert.deepEqual(JSON.parse(result.text), {
    error: "organization_data_unavailable", code: "organization_list_failed",
  });
  assert.deepEqual(app.diagnostics, ["[rr-live-data] organization_list_failed"]);

  const pending = app.request("/api/orgs");
  void app.request("/data/metrics.json");
  const exportRoot = path.dirname(app.exports("default")[0].dest);
  app.close();
  await pending;
  await nextTurn();
  assert.equal(app.exports("default")[0].killed, true);
  assert.equal(app.workers[1].killed, true);
  assert.equal(app.lists()[1].child.killed, true);
  assert.equal(app.watcher("data").closed, true);
  assert.equal(fs.existsSync(exportRoot), false);
});

test("team catalog is independent of slow history and reports", async t => {
  const app = setup(t);
  app.event("data", "role-runs.jsonl");
  const history = app.request("/data/orgs/default/workflow.json");
  const requests = Array.from({ length: 12 }, () => app.request("/data/orgs/default/catalog.json"));
  assert.equal(app.projections("catalog", "default").length, 1);
  app.projections("catalog", "default")[0].finish(null, '{"revision":"first"}');
  assert.deepEqual(await Promise.all(requests.map(revision)), Array(12).fill("first"));
  const first = app.projections("workflow", "default")[0];
  assert.equal(first.pending, true);
  app.event("data", "role-sessions/worker.json");
  app.tick(401);
  assert.equal(await revision(app.request("/data/orgs/default/catalog.json")), "first");
  assert.equal(app.exports("default").length, 0);
  first.finish(null, '{"revision":"history"}');
  assert.equal(await revision(history), "history");
  const dirtyRead = app.request("/data/workflow.json");
  const concurrent = app.request("/data/orgs/default/workflow.json");
  assert.equal(app.projections("workflow", "default").length, 2);
  assert.equal(await revision(app.request("/data/orgs/default/catalog.json")), "first");
  app.projections("workflow", "default")[1].finish(null, '{"revision":"new history"}');
  assert.equal(await revision(dirtyRead), "new history");
  assert.equal(await revision(concurrent), "new history");
  assert.equal(await revision(app.request("/data/workflow.json")), "new history");
  assert.equal(app.workers.length, 2);
});

test("workflow readers after a telemetry event wait for the next projection", async t => {
  const app = setup(t);
  const read = () => app.request("/data/orgs/default/workflow.json");
  const before = read();
  app.event("data", "role-sessions\\session.json");
  const after = [read(), read()];
  const projections = () => app.projections("workflow", "default");
  assert.equal(projections().length, 1);
  projections()[0].finish(null, '{"revision":"before"}');
  assert.equal(await revision(before), "before");
  await nextTurn();
  assert.equal(projections().length, 2);
  projections()[1].finish(null, '{"revision":"after"}');
  assert.deepEqual(await Promise.all(after.map(revision)), ["after", "after"]);
});

test("report prewarming follows interactive reads and limits idle export concurrency", async t => {
  const app = setup(t);
  const selected = app.request("/data/orgs/studio/catalog.json");
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  app.projections("catalog", "studio")[0].finish(null, '{"revision":"named catalog"}');
  assert.equal(await revision(selected), "named catalog");
  assert.equal(app.exports("default").length, 0);
  assert.equal(app.exports("studio").length, 0);

  app.tick(1500);
  const [initial] = app.exports("default");
  assert.ok(initial.pending);
  app.tick(1500);
  assert.equal(app.exports("studio").length, 0);
  writeFiles(initial, "default");
  initial.finish();
  await nextTurn();
  app.tick(1500);
  const [named] = app.exports("studio");
  assert.ok(named.pending);
  writeFiles(named, "named");
  named.finish();
  await nextTurn();
  assert.equal(await revision(app.request("/data/orgs/studio/metrics.json")), "named");
  assert.equal(app.exports("studio").length, 1);
});

test("organization list deadline includes time queued behind a catalog", async t => {
  const app = setup(t);
  const catalog = app.request("/data/orgs/default/catalog.json");
  const list = app.request("/api/orgs");
  assert.equal(app.lists().length, 0);
  app.tick(10_000);
  assert.equal((await list).status, 503);
  assert.equal(app.workers[0].killed, undefined);
  app.projections("catalog", "default")[0].finish(null, '{"revision":"catalog"}');
  assert.equal(await revision(catalog), "catalog");
  assert.equal(app.lists().length, 0);
});

test("usage and economics share a snapshot independent of the full report", async t => {
  const app = setup(t);
  const metrics = app.request("/data/metrics.json");
  const usage = app.request("/data/orgs/default/usage.json");
  const concurrent = app.request("/data/usage.json");
  const reviewed = app.request("/data/orgs/default/economics.json");
  const legacyReviewed = app.request("/data/economics.json");
  const [reports, usageExport] = app.exports("default");
  assert.ok(reports.parameters.includes("--skip-usage"));
  const controls = reports.parameters[reports.parameters.indexOf("pipeline.control_reuse") + 1];
  assert.equal(path.dirname(controls), path.dirname(reports.dest));
  assert.ok(!usageExport.parameters.includes("pipeline.control_reuse"));
  assert.ok(usageExport.parameters.includes("--usage-only"));
  assert.ok(usageExport.parameters.includes("--include-economics"));
  assert.ok(usageExport.parameters.includes("--keep-receipts"));
  assert.equal(app.exports("default").length, 2);

  assert.ok(reports.pending);
  assert.ok(usageExport.pending);
  app.event("data", "sessions.jsonl");
  writeEconomicsPair(usageExport, "first");
  usageExport.finish();
  assert.deepEqual(await Promise.all([usage, concurrent, reviewed, legacyReviewed].map(revision)),
    ["first usage", "first usage", "first economics", "first economics"]);
  assert.ok(reports.pending);
  writeFiles(reports, "report");
  reports.finish();
  assert.equal(await revision(metrics), "report");

  app.tick(1200);
  const refreshes = app.exports("default").slice(2);
  assert.equal(refreshes.filter(call => call.parameters.includes("--usage-only")).length, 1);
  assert.equal(refreshes.filter(call => call.parameters.includes("--skip-usage")).length, 1);
  assert.ok(refreshes.find(call => call.parameters.includes("--skip-usage")).parameters.includes(controls));
  const pairedRefresh = refreshes.find(call => call.parameters.includes("--usage-only"));
  assert.equal(fs.existsSync(path.join(pairedRefresh.dest, "history.jsonl")), false);
  writeEconomicsPair(pairedRefresh, "second");
  pairedRefresh.finish();
  await nextTurn();
  app.event("data", "experiments\\usage\\receipt.json");
  app.tick(401);
  assert.equal(app.exports("default").length, 4);
});

test("a missing sibling fails atomically and named economics reports revalidate scope", async t => {
  const app = setup(t);
  const named = name => app.request(`/data/orgs/studio/${name}.json`);
  const pair = [named("usage"), named("economics")];
  assert.equal(app.exports("studio").length, 0);
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  const [partial] = app.exports("studio");
  fs.writeFileSync(path.join(partial.dest, "usage.json"), '{"revision":"partial"}');
  partial.finish();
  for (const result of await Promise.all([...pair, named("usage")])) {
    assert.equal(result.status, 503);
    assert.deepEqual(JSON.parse(result.text), { error: "organization_data_unavailable", code: "export_failed" });
  }
  assert.equal(app.exports("studio").length, 1);
  assert.equal(fs.existsSync(partial.dest), false);
  assert.equal(app.exports("default").length, 0);

  app.tick(1000);
  const retry = [named("usage"), named("economics")];
  await nextTurn();
  const exportCall = app.exports("studio")[1];
  writeEconomicsPair(exportCall, "studio");
  exportCall.finish();
  assert.deepEqual(await Promise.all(retry.map(revision)), ["studio usage", "studio economics"]);
  app.event("orgs", "studio/org.yaml");
  const removed = [named("usage"), named("economics")];
  app.lists()[1].finish(null, JSON.stringify(currentOrgs.slice(0, 1)));
  for (const response of await Promise.all(removed)) assert.equal(response.status, 404);
  assert.equal(app.exports("studio").length, 2);
});

test("catalog refresh is bounded and cannot reuse results after team changes", async t => {
  const app = setup(t);
  const read = () => app.request("/data/orgs/default/catalog.json");
  const calls = () => app.projections("catalog", "default");
  const initial = read();
  calls()[0].finish(null, '{"revision":"first"}');
  assert.equal(await revision(initial), "first");
  app.tick(5001);
  assert.equal(await revision(read()), "first");
  calls()[1].finish(new Error("unavailable"));
  await nextTurn();
  app.tick(55_000);
  const expired = read();
  calls()[2].finish(new Error("unavailable"));
  assert.equal((await expired).status, 503);
  const recovered = read();
  calls()[3].finish(null, '{"revision":"next"}');
  assert.equal(await revision(recovered), "next");
  app.event("data", "teams.yaml");
  const changed = read();
  calls()[4].finish(null, '{"revision":"changed"}');
  assert.equal(await revision(changed), "changed");
});

test("named catalogs validate scope, discard stale responses and recover from errors", async t => {
  const app = setup(t);
  const read = () => app.request("/data/orgs/studio/catalog.json");
  const request = read();
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  const calls = () => app.projections("catalog", "studio");
  app.event("orgs", "studio/data/teams.yaml");
  calls()[0].finish(null, '{"revision":"outdated"}');
  await nextTurn();
  calls()[1].finish(null, '{"revision":"updated"}');
  assert.equal(await revision(request), "updated");
  assert.equal((await app.request("/data/orgs/invalid/catalog.json")).status, 404);
  app.event("orgs", "studio/knowledge/roles/editor.md");
  const changed = read();
  app.lists()[1].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  calls()[2].finish(new Error("private data"));
  const failed = await changed;
  assert.equal(failed.status, 503);
  assert.doesNotMatch(failed.text, /private data|updated/);
  const retry = read();
  await nextTurn();
  calls()[3].finish(null, '{"revision":"recovered"}');
  assert.equal(await revision(retry), "recovered");
  assert.equal(app.exports("studio").length, 0);
});

test("project board, preview, waiting chat and chat name writes are not telemetry, but records beside them still are", async t => {
  const app = setup(t);
  void app.request("/data/metrics.json");
  const [initial] = app.exports("default");
  writeFiles(initial, "default");
  initial.finish();
  const studio = app.request("/data/orgs/studio/metrics.json");
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  const [named] = app.exports("studio");
  writeFiles(named, "studio");
  named.finish();
  assert.equal(await revision(studio), "studio");
  for (const file of ["project-board", "project-board\\board.json", "project-board/index-cache.json",
    "project-board\\.board.json.1.tmp", "previews", "previews\\index.json", "previews/media",
    "previews\\media\\0a.png", "waiting", "waiting\\0a.json", "chat-names", "chat-names/0a.json"]) {
    app.event("data", file, "rename");
    app.event("data", file);
    app.event("orgs", `studio\\data\\${file}`, "rename");
    app.event("orgs", `studio/data/${file}`);
  }
  // Windows reports the parent folders when the board folder is created inside them.
  app.event("orgs", "studio\\data");
  app.event("orgs", "studio");
  app.tick(1000);
  assert.equal(app.exports("default").length, 1);
  assert.equal(app.exports("studio").length, 1);
  assert.equal(app.lists().length, 1);
  assert.equal(await revision(app.request("/data/orgs/studio/metrics.json")), "studio");
  assert.equal(await revision(app.request("/data/orgs/default/metrics.json")), "default");

  // Saved previews have no address among the exported records.
  assert.equal((await app.request("/data/orgs/studio/previews/index.json")).status, 404);
  assert.equal((await app.request("/data/previews/index.json")).status, "next");

  app.event("data", "role-sessions\\a.json");
  app.event("orgs", "studio\\data\\role-sessions\\a.json");
  app.tick(400);
  assert.equal(app.exports("default").length, 2);
  assert.equal(app.exports("studio").length, 2);
  // A replaced data folder still discards what was read from the old one.
  app.event("orgs", "studio\\data", "rename");
  const replaced = app.request("/data/orgs/studio/metrics.json");
  assert.equal(app.lists().length, 2);
  app.lists()[1].finish(null, JSON.stringify(currentOrgs.slice(0, 1)));
  assert.equal((await replaced).status, 404);
});

function studioRecords(t, { added = false } = {}) {
  const home = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "rr-records-test-")));
  const studio = path.join(home, "orgs", "studio");
  // Whole seconds, which utimes can restore exactly. Each write gets a later time.
  let seconds = 1_700_000_000;
  const write = (file, text) => {
    fs.mkdirSync(path.dirname(path.join(studio, file)), { recursive: true });
    fs.writeFileSync(path.join(studio, file), text);
    fs.utimesSync(path.join(studio, file), seconds, ++seconds);
  };
  if (!added) write("org.yaml", "id: studio");
  write("knowledge/roles/editor.md", "first");
  write("data/teams.yaml", "teams: []");
  write("data/role-sessions/session.json", "{}");
  for (const folder of ["knowledge", "knowledge/roles"]) fs.utimesSync(path.join(studio, folder), seconds, seconds);
  const read = fs.readFileSync;
  const readMock = t.mock.method(fs, "readFileSync", (file, ...rest) =>
    String(file).endsWith(".records-location.json") ? JSON.stringify({ home }) : read(file, ...rest));
  const app = setup(t);
  t.after(() => {
    readMock.mock.restore();
    fs.rmSync(home, { recursive: true, force: true });
  });
  // Windows reports a file as changed when reading it updates its access time.
  const readFile = file => {
    const { mtime } = fs.statSync(path.join(studio, file));
    fs.utimesSync(path.join(studio, file), new Date(), mtime);
    app.event("orgs", `studio/${file}`);
  };
  return { app, studio, write, readFile };
}

test("files that an export only reads do not discard its result", async t => {
  const { app, readFile } = studioRecords(t);
  const report = app.request("/data/orgs/studio/metrics.json");
  const activity = app.request("/data/orgs/studio/workflow.json");
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  for (const file of ["org.yaml", "knowledge", "knowledge/roles", "knowledge/roles/editor.md", "data/teams.yaml"]) readFile(file);
  const [call] = app.exports("studio");
  writeFiles(call, "only");
  call.finish();
  app.projections("workflow", "studio")[0].finish(null, '{"revision":"activity"}');
  assert.equal(await revision(report), "only");
  assert.equal(await revision(activity), "activity");
  assert.equal(app.exports("studio").length, 1);
  assert.equal(app.lists().length, 1);
});

test("every kind of edit to a file that was read still discards the result", async t => {
  const { app, studio, write, readFile } = studioRecords(t);
  const role = "knowledge/roles/editor.md";
  const edits = [
    () => { write(role, "a longer text"); app.event("orgs", `studio/${role}`); },
    () => { write(role, "another  text"); app.event("orgs", `studio/${role}`); }, // The same size.
    () => { write("knowledge/new.md", "new"); app.event("orgs", "studio/knowledge/new.md", "rename"); },
    () => { fs.rmSync(path.join(studio, "knowledge/new.md")); app.event("orgs", "studio/knowledge/new.md", "rename"); },
    () => { write("data/teams.yaml", "teams: [one]"); app.event("orgs", "studio/data/teams.yaml"); },
    () => { write("org.yaml", "id: studio\nname: Studio"); app.event("orgs", "studio/org.yaml"); },
    // The notice of an edit can be late, after the file was read again.
    () => { write(role, "late"); app.event("orgs", `studio/${role}`); },
  ];
  const finish = async (name) => {
    for (const list of app.lists().filter(call => call.pending)) list.finish(null, JSON.stringify(currentOrgs));
    await nextTurn();
    const call = app.exports("studio").at(-1);
    writeFiles(call, name);
    call.finish();
    await nextTurn();
  };
  let report = app.request("/data/orgs/studio/metrics.json");
  await finish("start");
  assert.equal(await revision(report), "start");
  for (const [index, edit] of edits.entries()) {
    readFile(role);
    edit();
    report = app.request("/data/orgs/studio/metrics.json");
    await finish(`edit ${index}`);
    assert.equal(await revision(report), `edit ${index}`);
  }
  assert.equal(app.exports("studio").length, edits.length + 1);
});

for (const added of [false, true]) {
  test(`a late notice of an edited manifest refreshes the list${added ? " for an added organization" : ""}`, async t => {
    const { app, write } = studioRecords(t, { added });
    if (added) write("org.yaml", "id: studio");
    const list = app.request("/api/orgs");
    app.lists()[0].finish(null, JSON.stringify(currentOrgs));
    await list;
    write("org.yaml", "id: studio\nname: Renamed");
    app.request("/data/orgs/studio/metrics.json").catch(() => {});
    await nextTurn();
    assert.equal(app.lists().length, 1);
    app.event("orgs", "studio/org.yaml");
    const renamed = app.request("/api/orgs");
    assert.equal(app.lists().length, 2);
    app.lists()[1].finish(null, JSON.stringify([{ id: "studio", name: "Renamed", valid: true }]));
    assert.equal(JSON.parse((await renamed).text)[0].name, "Renamed");
  });
}

test("reading a session record does not start another export", async t => {
  const { app, write, readFile } = studioRecords(t);
  const record = "data/role-sessions/session.json";
  const report = app.request("/data/orgs/studio/metrics.json");
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  readFile(record); // Not known yet, so it counts as new.
  const [first] = app.exports("studio");
  writeFiles(first, "first");
  first.finish();
  assert.equal(await revision(report), "first");
  app.tick(1200);
  const second = app.exports("studio")[1];
  for (let i = 0; i < 3; i += 1) readFile(record);
  writeFiles(second, "second");
  second.finish();
  await nextTurn();
  app.tick(1200);
  assert.equal(app.exports("studio").length, 2);
  write(record, '{"turn":1}');
  app.event("orgs", `studio/${record}`);
  app.tick(1200);
  assert.equal(app.exports("studio").length, 3);
});

test("a load that definitions keep interrupting is logged without private details", async t => {
  const app = setup(t);
  const report = app.request("/data/orgs/studio/metrics.json");
  app.lists()[0].finish(null, JSON.stringify(currentOrgs));
  await nextTurn();
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const call = app.exports("studio").at(-1);
    app.event("orgs", "studio/knowledge/private-name.md");
    for (const list of app.lists().filter(item => item.pending)) list.finish(null, JSON.stringify(currentOrgs));
    writeFiles(call, "discarded");
    call.finish();
    for (let i = 0; i < 3; i += 1) {
      await nextTurn();
      for (const list of app.lists().filter(item => item.pending)) list.finish(null, JSON.stringify(currentOrgs));
    }
  }
  assert.equal((await report).status, 503);
  assert.ok(app.diagnostics.includes("[rr-live-data] export_invalidated_during_request org=studio"));
  assert.ok(app.diagnostics.every(line => !line.includes("private-name")));
});

const source = "pipeline/src/pipeline/control_reuse.py";

test("source edits wait for quiet, ignore reads and bytecode, and refresh a fresh Default snapshot", async t => {
  const app = setup(t);
  assert.equal(app.folder("packages"), path.resolve("..", "packages"));
  app.event("packages", source);
  app.event("packages", "pipeline/src/__pycache__/temp", "rename");
  app.event("packages", "pipeline/src/cache.pyc");
  app.event("packages", "pipeline/tests/example.py");
  app.tick(1500);
  const [startup] = app.exports("default");
  writeFiles(startup, "old");
  startup.finish();
  await nextTurn();
  app.tick(10_000);
  assert.equal(app.exports("default").length, 1);

  app.event("packages", "new-package\\src\\config.yaml", "rename");
  app.tick(9000);
  app.event("packages", "new-package/src/config.yaml");
  const old = app.request("/data/metrics.json");
  assert.equal(await revision(old), "old");
  const ttl = app.exports("default")[1];
  app.tick(9000);
  writeFiles(ttl, "fresh");
  ttl.finish();
  await nextTurn();
  app.tick(999);
  assert.equal(app.exports("default").length, 2);
  app.tick(1);
  const update = app.exports("default")[2];
  assert.equal(update.command, "pipeline.control_reuse");
  assert.equal(update.options.timeout, 300_000);
  assert.equal(await revision(app.request("/data/metrics.json")), "fresh");
  assert.deepEqual(update.priorities, [os.constants.priority.PRIORITY_LOW]);
  app.event("packages", source);
  writeFiles(update, "updated");
  update.finish();
  await nextTurn();
  assert.equal(await revision(app.request("/data/metrics.json")), "updated");
  app.tick(10_000);
  assert.equal(app.exports("default").length, 3);
  await app.close();
  assert.ok(app.watcher("packages").closed);
});

for (const pageFirst of [true, false]) {
  test(`waiting page promotes the interpreter when its PID arrives ${pageFirst ? "after" : "before"} the page`, async t => {
    const app = setup(t);
    app.tick(1500);
    const [startup] = app.exports("default");
    const { PRIORITY_LOW, PRIORITY_NORMAL } = os.constants.priority;
    const expected = [[startup.pid, PRIORITY_LOW]];
    const request = () => {
      expected.push([startup.pid, PRIORITY_NORMAL]);
      return app.request("/data/metrics.json");
    };
    let page = pageFirst ? request() : undefined;
    startup.stdout.write("42");
    assert.deepEqual(app.priorities(), expected);
    startup.stdout.write("17\r\n1234\n");
    if (!pageFirst) {
      assert.deepEqual(app.priorities(), expected);
      page = request();
    }
    assert.deepEqual(app.priorities(), [...expected, [4217, PRIORITY_NORMAL]]);
    writeFiles(startup, "ready");
    startup.finish();
    assert.equal(await revision(page), "ready");
  });
}

test("startup runs at low priority and a waiting page promotes it, then recovers from timeout", async t => {
  const app = setup(t);
  app.tick(1500);
  const [startup] = app.exports("default");
  assert.equal(startup.options.timeout, 300_000);
  assert.deepEqual(startup.priorities, [os.constants.priority.PRIORITY_LOW]);
  const page = app.request("/data/metrics.json");
  assert.deepEqual(startup.priorities, [os.constants.priority.PRIORITY_LOW, os.constants.priority.PRIORITY_NORMAL]);
  startup.finish(Object.assign(new Error("private"), { killed: true, signal: "SIGKILL", code: null }));
  await nextTurn();
  assert.deepEqual(app.diagnostics, ["[rr-live-data] export_timed_out org=default"]);
  const retry = app.exports("default")[1];
  assert.equal(retry.options.timeout, 60_000);
  assert.deepEqual(retry.priorities, []);
  writeFiles(retry, "page");
  retry.finish();
  assert.equal(await revision(page), "page");
});

test("source refresh waits for all exports and coalesces edits during the refresh", async t => {
  const app = setup(t);
  app.tick(1500);
  const usagePage = app.request("/data/usage.json");
  const [startup, usage] = app.exports("default");
  app.event("packages", "pipeline/src/changed.py");
  app.tick(10_000);
  assert.equal(app.exports("default").length, 2);
  writeFiles(startup, "initial");
  startup.finish();
  await nextTurn();
  assert.equal(app.exports("default").length, 2);
  writeEconomicsPair(usage, "ok");
  usage.finish();
  await usagePage;
  const update = app.exports("default")[2];
  app.event("packages", "runtime/src/a.py");
  app.tick(10_000);
  app.event("packages", "runtime/src/b.py");
  app.tick(10_000);
  assert.equal(app.exports("default").length, 3);
  writeFiles(update, "first");
  update.finish();
  await nextTurn();
  const followup = app.exports("default")[3];
  writeFiles(followup, "second");
  followup.finish();
  await nextTurn();
  assert.equal(await revision(app.request("/data/metrics.json")), "second");
  app.tick(10_000);
  assert.equal(app.exports("default").length, 4);
});

test("failed source refresh keeps the snapshot and allows only normal renewal until another edit", async t => {
  const app = setup(t);
  app.tick(1500);
  const [startup] = app.exports("default");
  writeFiles(startup, "kept");
  startup.finish();
  await nextTurn();
  app.event("packages", "runtime/src/file.py");
  app.tick(10_000);
  const update = app.exports("default")[1];
  assert.equal(await revision(app.request("/data/metrics.json")), "kept");
  update.finish(new Error("private"));
  await nextTurn();
  assert.deepEqual(app.diagnostics, ["[rr-live-data] export_failed org=default"]);
  assert.ok(fs.existsSync(startup.dest));
  app.tick(55_000);
  app.tick(1500);
  const renewal = app.exports("default")[2];
  assert.equal(renewal.options.timeout, 60_000);
  assert.deepEqual(renewal.priorities, []);
  assert.equal(app.exports("default").filter(call => call.options.timeout === 300_000).length, 2);
  renewal.finish(new Error("normal renewal failed"));
  await nextTurn();
  app.event("packages", "runtime/src/another.py");
  app.tick(10_000);
  const next = app.exports("default")[3];
  const page = app.request("/data/metrics.json");
  assert.deepEqual(next.priorities, [os.constants.priority.PRIORITY_LOW, os.constants.priority.PRIORITY_NORMAL]);
  app.event("packages", "runtime/src/during.py");
  app.tick(10_000);
  next.finish(new Error("private"));
  await nextTurn();
  const retry = app.exports("default")[4];
  assert.equal(retry.options.timeout, 60_000);
  writeFiles(retry, "recovered");
  retry.finish();
  assert.equal(await revision(page), "recovered");
  const queued = app.exports("default")[5];
  assert.equal(queued.options.timeout, 300_000);
  writeFiles(queued, "latest");
  queued.finish();
  await nextTurn();
  assert.equal(await revision(app.request("/data/metrics.json")), "latest");
});

test("a waiting page gets a normal export when the background snapshot is already too old", async t => {
  const app = setup(t);
  app.tick(1500);
  const [startup] = app.exports("default");
  const page = app.request("/data/metrics.json");
  app.tick(65_000);
  writeFiles(startup, "stale");
  startup.finish();
  await nextTurn();
  const fresh = app.exports("default")[1];
  assert.equal(fresh.options.timeout, 60_000);
  assert.deepEqual(fresh.priorities, []);
  writeFiles(fresh, "latest");
  fresh.finish();
  assert.equal(await revision(page), "latest");
});
