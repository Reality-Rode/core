import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough } from "node:stream";
import test from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";
import { liveOrganizationRegistries } from "../server/liveDataPlugin.ts";
import projectBoardPlugin from "../server/projectBoardPlugin.ts";

const index = { version: "v1", revision: 0, projects: [], features: [] };

function setup(t, answer) {
  const requests = [];
  const spawns = [];
  const mocked = t.mock.method(childProcess, "spawn", (_exe, args, options) => {
    spawns.push({ args, options });
    const child = Object.assign(new EventEmitter(), {
      stdin: new EventEmitter(), stdout: new PassThrough(), stderr: new PassThrough(), kill() {},
    });
    child.stdin.write = line => {
      const request = JSON.parse(line);
      requests.push(request);
      queueMicrotask(() => child.stdout.write(JSON.stringify(answer(request)) + "\n"));
    };
    return child;
  });
  syncBuiltinESMExports();
  t.mock.method(console, "warn", () => {});
  process.env.RR_WORKFLOW_OPERATOR_TOKEN = "fixture-operator";
  const server = { httpServer: new EventEmitter(), middlewares: { use(handler) { handle = handler; } } };
  let handle;
  liveOrganizationRegistries.set(server, async () => [{ id: "studio" }]);
  projectBoardPlugin().configureServer(server);
  t.after(() => {
    server.httpServer.emit("close");
    delete process.env.RR_WORKFLOW_OPERATOR_TOKEN;
    mocked.mock.restore();
    syncBuiltinESMExports();
  });
  return {
    requests,
    spawns,
    request: (url, headers = {}, method = "GET") => new Promise((resolve, reject) => {
      const res = {
        statusCode: 200, headers: {},
        setHeader(key, value) { this.headers[key] = value; },
        end(body) {
          resolve({ status: this.statusCode, json: body ? JSON.parse(body) : undefined, headers: this.headers });
        },
      };
      handle({ method, url, headers: { host: "127.0.0.1:5173", ...headers } }, res,
        () => resolve({ status: "next" })).catch(reject);
    }),
  };
}

const ok = data => ({ ok: true, data });

test("the index carries an ETag, answers 304 and shares one read between simultaneous polls", async t => {
  const app = setup(t, request => ok(request.version === "v1" ? { unchanged: true } : index));
  const [first, second] = await Promise.all([1, 2].map(() => app.request("/api/orgs/default/projects")));
  assert.deepEqual([first.status, first.json, first.headers.ETag], [200, index, '"v1"']);
  assert.equal(first.headers["Cache-Control"], "no-store");
  assert.deepEqual(second.json, index);
  assert.equal(app.requests.length, 1);
  for (const header of ['"v1"', "v1", 'W/"v1"']) {
    const cached = await app.request("/api/orgs/default/projects", { "if-none-match": header });
    assert.deepEqual([cached.status, cached.json, cached.headers.ETag], [304, undefined, '"v1"']);
  }
  assert.equal(app.spawns.length, 1);
  assert.deepEqual(app.spawns[0].args, ["-B", "-P", "-m", "pipeline.project_board", "serve"]);
  assert.equal("RR_WORKFLOW_OPERATOR_TOKEN" in app.spawns[0].options.env, false);
});

test("items are selected by feature or unsorted project", async t => {
  const app = setup(t, () => ok({ version: "v1", items: [] }));
  assert.equal((await app.request("/api/orgs/studio/projects/items?feature=f-1")).status, 200);
  assert.equal((await app.request("/api/orgs/studio/projects/items?unsorted=p-1")).status, 200);
  assert.deepEqual(app.requests, [
    { kind: "items", org: "studio", feature: "f-1" }, { kind: "items", org: "studio", unsorted: "p-1" },
  ]);
  for (const query of ["", "?feature=a&unsorted=b"]) {
    assert.equal((await app.request("/api/orgs/studio/projects/items" + query)).status, 404);
  }
  assert.equal(app.requests.length, 2);
});

test("foreign hosts and origins, unknown organizations and other methods never reach the reader", async t => {
  const app = setup(t, () => ok(index));
  for (const headers of [{ host: "other.invalid" }, { host: "" }, { origin: "https://other.invalid" },
    { origin: "null" }]) {
    const refused = await app.request("/api/orgs/default/projects", headers);
    assert.deepEqual([refused.status, refused.json], [403, undefined]);
  }
  for (const url of ["/api/orgs/missing/projects", "/api/orgs/Bad_Id/projects"]) {
    assert.equal((await app.request(url)).status, 404);
  }
  assert.equal((await app.request("/api/orgs/default/projects", {}, "POST")).status, "next");
  assert.equal((await app.request("/api/orgs/default/author/project-board")).status, "next");
  assert.equal(app.requests.length, 0);
});

test("missing features, unreadable boards and failures are told apart without private detail", async t => {
  const replies = [ok({ notFound: true }), ok({ error: "board_unreadable" }),
    { ok: false, error: "private diagnostic" }];
  const app = setup(t, () => replies.shift());
  const url = "/api/orgs/default/projects/items?feature=f-1";
  assert.equal((await app.request(url)).status, 404);
  const corrupt = await app.request("/api/orgs/default/projects");
  assert.deepEqual([corrupt.status, corrupt.json.code], [503, "board_unreadable"]);
  const failed = await app.request("/api/orgs/default/projects");
  assert.deepEqual([failed.status, failed.json.code], [503, "projects_unavailable"]);
  assert.doesNotMatch(JSON.stringify(failed.json), /private/);
});

function studio() {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host: "127.0.0.1" } });
  const tag = plugin.transformIndexHtml("").tags.find(item => item.attrs.name === "rr-author-token");
  let handle;
  plugin.configureServer({ middlewares: { use(handler) { handle = handler; } } });
  return async ({ method = "POST", url = "/api/orgs/default/author/project-board", body, origin,
    authorized = true, contentType = "application/json" } = {}) => {
    const req = Object.assign(new EventEmitter(), {
      method, url, socket: { remoteAddress: "127.0.0.1" },
      headers: { host: "127.0.0.1:5173", origin, "content-type": contentType,
        ...(authorized && { authorization: "Bearer " + tag.attrs.content }) },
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

test("saving requires the local token, a JSON object within 64 KB and runs the save command", async t => {
  const calls = [];
  const mocked = t.mock.method(childProcess, "spawn", (_exe, args) => {
    const child = Object.assign(new EventEmitter(), {
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(),
    });
    let body = "";
    child.stdin.on("data", bytes => { body += bytes; });
    child.stdin.on("end", () => {
      calls.push({ args, body });
      child.stdout.write(JSON.stringify({ ok: true, revision: 1 }));
      child.emit("close", 0);
    });
    return child;
  });
  syncBuiltinESMExports();
  t.after(() => { mocked.mock.restore(); syncBuiltinESMExports(); });
  const invoke = studio();
  assert.equal((await invoke({ authorized: false, body: "{}" })).status, 401);
  assert.equal((await invoke({ origin: "https://other.invalid", body: "{}" })).status, 403);
  assert.equal((await invoke({ method: "GET" })).status, 404);
  assert.equal((await invoke({ url: "/api/author/project-board", body: "{}" })).status, 404);
  assert.equal((await invoke({ contentType: "text/plain", body: "{}" })).status, 415);
  for (const body of ["[", "[]", "null"]) assert.equal((await invoke({ body })).status, 400);
  assert.equal((await invoke({ body: " ".repeat(64 * 1024 + 1) })).status, 413);
  assert.equal(calls.length, 0);
  const body = JSON.stringify({ revision: 0, action: "unmerge", feature_id: "f-1" });
  assert.deepEqual(await invoke({ body }), { status: 200, json: { ok: true, revision: 1 } });
  assert.deepEqual([calls[0].args.slice(0, 3), calls[0].args.slice(-3), calls[0].body],
    [["-B", "-m", "pipeline.project_board"], ["--org", "default", "save"], body]);
});
