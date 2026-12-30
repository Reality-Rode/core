import assert from "node:assert/strict";
import test from "node:test";
import childProcess from "node:child_process";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough } from "node:stream";
import { jsonWorker } from "../server/panelWorker.ts";
import { EventEmitter } from "node:events";
import { usesStudioWorker } from "../server/studioJobs.ts";
import authoringPlugin, { studioWorker } from "../server/authoringPlugin.ts";
import { liveOrganizationRegistries } from "../server/liveDataPlugin.ts";

// Exercise the real middleware without binding a port, opening a project or
// invoking an operator process. All of these requests must stop at the boundary.
function localStudio(host = "127.0.0.1", readRegistry) {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host } });
  const tag = plugin.transformIndexHtml("")?.tags?.find(item => item.attrs.name === "rr-author-token");
  let handle;
  const server = { middlewares: { use(handler) { handle = handler; } } };
  if (readRegistry) liveOrganizationRegistries.set(server, readRegistry);
  plugin.configureServer(server);
  return async (url, { method = "POST", authenticated = true, remoteAddress = "127.0.0.1", origin, job, contentType, body } = {}) => {
    const req = Object.assign(new PassThrough(), {
      method, url, socket: { remoteAddress },
      headers: {
        host: "127.0.0.1:5173", origin,
        ...(contentType && { "content-type": contentType }),
        ...(job && { "x-studio-job": job }),
        ...(authenticated && tag && { authorization: "Bearer " + tag.attrs.content }),
      },
    });
    const res = { setHeader() {}, end() {} };
    const reply = handle(req, res, () => assert.fail("request bypassed the authoring boundary"));
    req.end(body);
    await reply;
    return res.statusCode;
  };
}

test("dashboard checks and updates require a scoped local authoring session", async () => {
  const url = "/api/orgs/default/author/dashboard-update";
  const invoke = localStudio();
  for (const method of ["GET", "POST"]) {
    assert.equal(await invoke(url, { method, authenticated: false }), 401);
    assert.equal(await invoke(url, { method, origin: "https://other.invalid" }), 403);
    assert.equal(await invoke(url, { method, remoteAddress: "192.0.2.1" }), 403);
    assert.equal(await localStudio("0.0.0.0")(url, { method }), 403);
    assert.equal(await invoke("/api/author/dashboard-update", { method }), 404);
  }
  assert.equal(await invoke(url, { method: "DELETE" }), 404);
});

test("scoped authoring reads reuse the registry only for authenticated named requests", async () => {
  let reads = 0;
  const invoke = localStudio("127.0.0.1", async () => {
    reads += 1;
    return [{ id: "demo", name: "Demo" }];
  });
  const url = id => `/api/orgs/${id}/author/proposals?id=INVALID`;
  assert.equal(await invoke(url("demo"), { method: "GET", authenticated: false }), 401);
  assert.equal(await invoke(url("default"), { method: "GET" }), 400);
  assert.equal(reads, 0);
  assert.equal(await invoke(url("missing"), { method: "GET" }), 404);
  assert.equal(await invoke(url("demo"), { method: "GET" }), 400);
  assert.equal(reads, 2);
});

for (const command of ["project/instructions", "workflow/documents", "provider/login/start", "provider/login/poll",
  "provider/login/cancel", "provider/test", "provider/default", "provider/disconnect", "provider/claude/cancel"]) {
  test(command + " requires a scoped, authenticated same-origin desktop session", async () => {
    const url = "/api/orgs/demo/author/" + command;
    const invoke = localStudio();
    assert.equal(await invoke(url, { authenticated: false }), 401);
    assert.equal(await invoke(url, { origin: "https://other.invalid" }), 403);
    assert.equal(await invoke(url, { remoteAddress: "192.0.2.1" }), 403);
    assert.equal(await invoke("/api/author/" + command), 404);
    assert.equal(await localStudio("0.0.0.0")(url), 403);
  });
}

test("owner review requests require the scoped local desktop and reject malformed input", async () => {
  const invoke = localStudio();
  for (const command of ["approve-manager", "approve-feedback", "policy-metadata"]) {
    const url = "/api/orgs/demo/author/" + command;
    assert.equal(await invoke(url, { authenticated: false }), 401);
    assert.equal(await invoke(url, { origin: "https://other.invalid" }), 403);
    assert.equal(await invoke(url, { remoteAddress: "192.0.2.1" }), 403);
    assert.equal(await localStudio("0.0.0.0")(url), 403);
    assert.equal(await invoke("/api/author/" + command), 404);
    assert.equal(await invoke(url, { method: "GET" }), 404);
    assert.equal(await invoke(url, { job: "owner-review-job" }), 404);
  }
  assert.equal(await invoke("/api/orgs/default/author/approve-manager"), 404);
  const metadata = "/api/orgs/default/author/policy-metadata";
  assert.equal(await invoke(metadata), 415);
  const json = { contentType: "application/json" };
  assert.equal(await invoke(metadata, { ...json, body: "[]" }), 400);
  assert.equal(await invoke(metadata, { ...json, body: "{}".padEnd(129 * 1024) }), 413);
  assert.equal(await invoke(metadata, { ...json, body: "[]".padEnd(40 * 1024) }), 400);
  const feedback = "/api/orgs/default/author/approve-feedback";
  assert.equal(await invoke(feedback, { ...json, body: "{}".padEnd(33 * 1024) }), 413);
  const id = "feedback-" + "1".repeat(32);
  assert.equal(await invoke(feedback, { ...json, body: JSON.stringify({ id, revision: "stale" }) }), 400);
  assert.equal(await invoke(feedback, { ...json, body: JSON.stringify({
    id, revision: "2".repeat(64), confirm_security_weakening: true,
  }) }), 400);
});

test("owner policy actions forward their body to the fixed Python bridge for the selected organization", async t => {
  const calls = [];
  const mock = t.mock.method(childProcess, "spawn", (_python, args, options) => {
    const child = Object.assign(new EventEmitter(), {
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(),
    });
    const call = { args, options, input: "" };
    calls.push(call);
    child.stdin.on("data", chunk => { call.input += chunk; });
    child.stdin.once("finish", () => {
      child.stdout.write(JSON.stringify(args[1] === "-m"
        ? [{ id: "demo", valid: true }] : { ok: true }));
      child.emit("close", 0);
    });
    return child;
  });
  syncBuiltinESMExports();
  try {
    const invoke = localStudio();
    const revision = "a".repeat(64);
    const cases = [
      ["demo", "approve-manager", "pipeline.authoring", "studio_approve_manager", { id: "manager-" + "1".repeat(32), revision }],
      ["default", "approve-feedback", "pipeline.feedback_review", "studio_approve_feedback", { id: "feedback-" + "2".repeat(32), revision }],
      ["demo", "policy-metadata", "pipeline.policy_metadata", "studio_edit_metadata", { updates: [{ id: "policy-test", tags: ["qa"] }] }],
    ];
    for (const [org, action, module, entry, payload] of cases) {
      const body = JSON.stringify(payload);
      const status = await invoke("/api/orgs/" + org + "/author/" + action, { contentType: "application/json", body });
      assert.equal(status, 200);
      const { args, options, input } = calls.at(-1);
      assert.deepEqual(args, ["-B", "-c", "from " + module + " import " + entry + "; raise SystemExit(" + entry + "())", org]);
      assert.equal(options.shell, false);
      assert.equal(Object.hasOwn(options.env, "RR_WORKFLOW_OPERATOR_TOKEN"), false);
      assert.equal(input, body);
    }
    assert.equal(calls.filter(call => call.args[1] === "-m").length, 2);
  } finally {
    mock.mock.restore();
    syncBuiltinESMExports();
  }
});

test("the model catalog is private to scoped local authoring", async () => {
  const invoke = localStudio();
  const url = "/api/orgs/default/author/provider/catalog";
  const method = "GET";
  assert.equal(await invoke(url, { method, authenticated: false }), 401);
  assert.equal(await invoke(url, { method, origin: "https://other.invalid" }), 403);
  assert.equal(await invoke(url, { method, remoteAddress: "192.0.2.1" }), 403);
  assert.equal(await invoke("/api/author/provider/catalog", { method }), 404);
  assert.equal(await localStudio("0.0.0.0")(url, { method }), 403);
});

test("all managed choices use the owned worker, including conflicting provider fields", () => {
  for (const command of ["draft", "refine"]) {
    for (const provider of ["codex-local", "gemini", "claude-code", "claude-local"]) {
      assert.equal(usesStudioWorker(command, { provider }), true);
    }
    assert.equal(usesStudioWorker(command, { provider: "webhook", choice: "stale" }), true);
    assert.equal(usesStudioWorker(command, { provider: "cli", revision: null }), true);
    assert.equal(usesStudioWorker(command, { provider: "mock" }), false);
    assert.equal(usesStudioWorker(command, { provider: "cli" }), false);
  }
  assert.equal(usesStudioWorker("project/plan", {}), true);
  assert.equal(usesStudioWorker("shadow/scenarios", { provider: "local" }), true);
});

test("panel reads require desktop authorization and valid identifiers before worker dispatch", async () => {
  const invoke = localStudio();
  for (const path of ["proposals", "proposals?id=example&preview=1", "doc?kind=role&id=example"]) {
    const url = "/api/orgs/default/author/" + path;
    assert.equal(await invoke(url, { method: "GET", authenticated: false }), 401);
    assert.equal(await invoke(url, { method: "GET", origin: "https://other.invalid" }), 403);
  }
  for (const path of ["proposals?id=../outside", "doc?kind=role&id=../outside", "doc?kind=other&id=x"]) {
    assert.equal(await invoke("/api/orgs/default/author/" + path, { method: "GET" }), 400);
  }
});

test("abandoned preview reads leave the queue and late replies cannot reach a new selection", async t => {
  const child = Object.assign(new EventEmitter(), {
    stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(), kill() {},
  });
  const writes = [];
  child.stdin.on("data", data => writes.push(JSON.parse(data).id));
  const mock = t.mock.method(childProcess, "spawn", () => child);
  syncBuiltinESMExports();
  const worker = jsonWorker("python", ".", {}, []);
  t.after(() => {
    worker.close();
    mock.mock.restore();
    syncBuiltinESMExports();
  });
  const first = new AbortController();
  const second = new AbortController();
  const a = worker.request({ id: "a" }, 5000, first.signal);
  const b = worker.request({ id: "b" }, 5000, second.signal);
  const c = worker.request({ id: "c" }, 5000);
  first.abort();
  second.abort();
  await Promise.all([assert.rejects(a), assert.rejects(b)]);
  assert.equal(worker.pending, 2);
  child.stdout.write('{"ok":true,"data":{"id":"a"}}\n');
  assert.deepEqual(writes, ["a", "c"]);
  child.stdout.write('{"ok":true,"data":{"id":"c"}}\n');
  assert.deepEqual(await c, { id: "c" });
  assert.equal(worker.pending, 0);
});

for (const command of ["project/plan", "project/folder", "create-guided-project", "upgrade-guided-project", "provider/gemini/setup"]) {
  test(command + " is limited to authenticated POSTs from its organization scope", async () => {
    const org = command === "upgrade-guided-project" ? "garden" : "default";
    const otherOrg = org === "default" ? "garden" : "default";
    const url = "/api/orgs/" + org + "/author/" + command;
    const invoke = localStudio();
    assert.equal(await invoke(url, { authenticated: false }), 401);
    assert.equal(await invoke(url, { origin: "https://other.invalid" }), 403);
    assert.equal(await invoke(url, { remoteAddress: "192.0.2.1" }), 403);
    assert.equal(await invoke(url, { method: "GET" }), 404);
    assert.equal(await invoke("/api/author/" + command), 404);
    assert.equal(await invoke("/api/orgs/" + otherOrg + "/author/" + command), 404);
    assert.equal(await localStudio("0.0.0.0")(url), 403);
    if (command !== "project/plan") {
      assert.equal(await invoke(url, { job: "generation" }), 404);
    }
  });
}

test("a busy Studio worker drains Claude cancellations first, including after the caller disconnects", async t => {
  const child = Object.assign(new EventEmitter(), {
    stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(), kill() {},
  });
  const writes = [];
  child.stdin.on("data", data => writes.push(JSON.parse(data)));
  const mock = t.mock.method(childProcess, "spawn", () => child);
  syncBuiltinESMExports();
  const worker = studioWorker(".");
  t.after(() => {
    worker.stop();
    mock.mock.restore();
    syncBuiltinESMExports();
  });
  const busy = worker.request("default", "draft", { provider: "gemini" }, "binding");
  const cancel = handoff => worker.request("alpha", "provider/claude/cancel", { handoff });
  const queued = cancel("a".repeat(32));
  assert.equal(cancel("a".repeat(32)), queued);
  assert.equal((await cancel("invalid")).status, 400);
  assert.equal(writes.length, 1);
  assert.equal(writes[0].browser, "binding");
  assert.deepEqual(writes[0].payload, { provider: "gemini" });
  child.stdout.write('{"ok":true}\n');
  assert.equal((await busy).status, 200);
  assert.equal((await worker.request("alpha", "draft", {})).status, 503);
  assert.deepEqual(writes[1], { org: "alpha", command: "provider/claude/cancel", payload: { handoff: "a".repeat(32) } });
  child.stdout.write('{"ok":true}\n');
  assert.equal((await queued).status, 200);

  const pending = worker.request("alpha", "draft", {});
  const abandoned = cancel("b".repeat(32));
  child.emit("close");
  assert.equal((await pending).status, 503);
  assert.equal((await abandoned).status, 503);
  assert.equal(writes.length, 3);
});
