import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter, once } from "node:events";
import http from "node:http";
import { syncBuiltinESMExports } from "node:module";
import net from "node:net";
import { PassThrough } from "node:stream";
import { setImmediate as nextTurn, setTimeout as delay } from "node:timers/promises";
import test from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";
import { liveOrganizationRegistries } from "../server/liveDataPlugin.ts";
import projectBoardPlugin from "../server/projectBoardPlugin.ts";

const index = { version: "v1", revision: 0, projects: [], features: [] };
const ok = data => ({ ok: true, data });

// Both plugins share one server object, as under Vite. Only the Python worker is replaced.
function setup(t, answer, orgs = async () => [{ id: "studio" }]) {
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
      Promise.resolve(answer(request)).then(reply => child.stdout.write(JSON.stringify(reply) + "\n"));
    };
    return child;
  });
  syncBuiltinESMExports();
  t.mock.method(console, "warn", () => {});
  process.env.RR_WORKFLOW_OPERATOR_TOKEN = "fixture-operator";
  const handlers = [];
  const server = { httpServer: new EventEmitter(), middlewares: { use(handler) { handlers.push(handler); } } };
  liveOrganizationRegistries.set(server, orgs);
  const authoring = authoringPlugin();
  authoring.configResolved({ server: { host: "127.0.0.1" } });
  const tag = authoring.transformIndexHtml("").tags.find(item => item.attrs.name === "rr-author-token");
  authoring.configureServer(server);
  projectBoardPlugin().configureServer(server);
  t.after(() => {
    server.httpServer.emit("close");
    delete process.env.RR_WORKFLOW_OPERATOR_TOKEN;
    mocked.mock.restore();
    syncBuiltinESMExports();
  });
  const run = (req, res, done) => {
    let position = 0;
    const next = () => {
      const handler = handlers[position++];
      return handler ? handler(req, res, next) : done();
    };
    return next();
  };
  const call = (method, url, headers, body) => new Promise((resolve, reject) => {
    const req = Object.assign(new EventEmitter(), {
      method, url, socket: { remoteAddress: "127.0.0.1" }, headers: { host: "127.0.0.1:5173", ...headers },
    });
    const res = {
      statusCode: 200, headers: {}, once() {}, off() {},
      setHeader(key, value) { this.headers[key] = value; },
      end(text) {
        resolve({ status: this.statusCode, json: text ? JSON.parse(text) : undefined, headers: this.headers });
      },
    };
    req.on("newListener", event => {
      if (event !== "end") return;
      queueMicrotask(() => {
        if (body !== undefined) req.emit("data", Buffer.from(body));
        req.emit("end");
      });
    });
    Promise.resolve(run(req, res, () => resolve({ status: "next" }))).catch(reject);
  });
  return {
    requests,
    spawns,
    run,
    token: tag.attrs.content,
    request: (url, headers = {}, method = "GET") => call(method, url, headers),
    save: ({ method = "POST", url = "/api/orgs/default/author/project-board", body, origin,
      authorized = true, contentType = "application/json" } = {}) => call(method, url, {
      origin, "content-type": contentType, ...(authorized && { authorization: "Bearer " + tag.attrs.content }),
    }, body),
  };
}

const saved = { ok: true, revision: 1 };
const body = JSON.stringify({ revision: 0, action: "unmerge", feature_id: "f-1" });
const boardRequests = app => app.requests.filter(request => request.kind);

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

test("progress on a first read is passed on without a version", async t => {
  const reading = { reading: { done: 4, total: 9 } };
  const app = setup(t, () => ok(reading));
  for (const url of ["/api/orgs/default/projects/sessions", "/api/orgs/default/projects", "/api/orgs/default/projects/needs",
    "/api/orgs/default/projects/items?feature=f-1"]) {
    const reply = await app.request(url, { "if-none-match": '"v1"' });
    assert.deepEqual([reply.status, reply.json, reply.headers.ETag], [200, reading, undefined]);
  }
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

test("needs you has its own ETag and follows the same host and organization rules", async t => {
  const needs = { ok: true, version: "n1", items: [], unavailable: ["runs"] };
  const app = setup(t, request => ok(request.version === "n1" ? { unchanged: true } : needs));
  const url = "/api/orgs/studio/projects/needs";
  const first = await app.request(url);
  assert.deepEqual([first.status, first.json, first.headers.ETag], [200, needs, '"n1"']);
  const cached = await app.request(url, { "if-none-match": '"n1"' });
  assert.deepEqual([cached.status, cached.json, cached.headers.ETag], [304, undefined, '"n1"']);
  assert.deepEqual(app.requests, [{ kind: "needs", org: "studio" }, { kind: "needs", org: "studio", version: "n1" }]);
  assert.equal((await app.request(url, { host: "other.invalid" })).status, 403);
  assert.equal((await app.request("/api/orgs/missing/projects/needs")).status, 404);
  assert.equal((await app.request(url, {}, "POST")).status, "next");
  assert.equal(app.requests.length, 2);
});

test("sessions has its own ETag and follows the same host and organization rules", async t => {
  const sessions = { version: "n1", features: [] };
  const app = setup(t, request => ok(request.version === "n1" ? { unchanged: true } : sessions));
  const url = "/api/orgs/studio/projects/sessions";
  const first = await app.request(url);
  assert.deepEqual([first.status, first.json, first.headers.ETag], [200, sessions, '"n1"']);
  const cached = await app.request(url, { "if-none-match": '"n1"' });
  assert.deepEqual([cached.status, cached.json, cached.headers.ETag], [304, undefined, '"n1"']);
  assert.deepEqual(app.requests, [{ kind: "sessions", org: "studio" }, { kind: "sessions", org: "studio", version: "n1" }]);
  assert.equal((await app.request(url, { host: "other.invalid" })).status, 403);
  assert.equal((await app.request("/api/orgs/missing/projects/sessions")).status, 404);
  assert.equal((await app.request(url, {}, "POST")).status, "next");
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
  assert.equal(app.requests.length, 0);
});

test("addresses that do not parse pass through instead of stopping the server", async t => {
  const app = setup(t, () => ok(index));
  for (const url of ["//", "//?x=1", "///", "//[", "http://[", "\\\\"]) {
    for (const method of ["GET", "POST"]) {
      assert.equal((await app.request(url, {}, method)).status, "next", `${method} ${url}`);
    }
  }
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

test("saving requires the local token and a JSON object within 64 KB, and starts no other process", async t => {
  const app = setup(t, () => ok(saved));
  assert.equal((await app.save({ authorized: false, body })).status, 401);
  assert.equal((await app.save({ origin: "https://other.invalid", body })).status, 403);
  assert.equal((await app.save({ method: "GET" })).status, 404);
  assert.equal((await app.save({ url: "/api/author/project-board", body })).status, 404);
  assert.equal((await app.save({ url: "/api/orgs/missing/author/project-board", body })).status, 404);
  assert.equal((await app.save({ contentType: "text/plain", body })).status, 415);
  for (const bad of ["[", "[]", "null"]) assert.equal((await app.save({ body: bad })).status, 400);
  assert.equal((await app.save({ body: " ".repeat(64 * 1024 + 1) })).status, 413);
  assert.equal(app.requests.length, 0);

  const url = "/api/orgs/studio/author/project-board";
  assert.deepEqual(await app.save({ url, body }).then(r => [r.status, r.json]), [200, saved]);
  assert.deepEqual(app.requests, [{ kind: "save", org: "studio", request: JSON.parse(body) }]);
  assert.equal(app.spawns.length, 1);
});

test("a refused save is a 400 with its reason and a lost worker is a plain 503", async t => {
  const replies = [ok({ ok: false, error: "The board changed." }), { ok: false, error: "private diagnostic" }];
  const app = setup(t, () => replies.shift());
  const refused = await app.save({ body });
  assert.deepEqual([refused.status, refused.json], [400, { ok: false, error: "The board changed." }]);
  const failed = await app.save({ body });
  assert.equal(failed.status, 503);
  assert.doesNotMatch(failed.json.error, /private/);
});

test("a save goes ahead of waiting reads", async t => {
  const release = [];
  const app = setup(t, () => new Promise(resolve => release.push(resolve)));
  const reads = ["a", "b", "c"].map(id => app.request(`/api/orgs/default/projects/items?feature=${id}`));
  await nextTurn();
  const save = app.save({ body });
  await nextTurn();
  for (const data of [{ items: [] }, saved, { items: [] }, { items: [] }]) {
    release.shift()(ok(data));
    await delay(5);
  }
  assert.equal((await save).status, 200);
  await Promise.all(reads);
  assert.deepEqual(app.requests.map(request => request.kind), ["items", "save", "items", "items"]);
});

test("a save still happens when the browser leaves right after sending it", async t => {
  let lookups = 0;
  const app = setup(t, () => ok(saved), async () => {
    lookups += 1;
    await delay(100);
    return [{ id: "studio" }];
  });
  const server = http.createServer((req, res) => { void app.run(req, res, () => res.end()); });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  const { port } = server.address();
  const socket = net.connect(port, "127.0.0.1");
  socket.on("error", () => {});
  await once(socket, "connect");
  socket.write([
    "POST /api/orgs/studio/author/project-board HTTP/1.1", `Host: 127.0.0.1:${port}`,
    `Authorization: Bearer ${app.token}`, "Content-Type: application/json",
    `Content-Length: ${Buffer.byteLength(body)}`, "", body,
  ].join("\r\n"), () => setTimeout(() => socket.destroy(), 10));
  await once(socket, "close");
  assert.equal(boardRequests(app).length, 0, "the client left while the organization was still being checked");
  for (let waited = 0; waited < 100 && !boardRequests(app).length; waited += 1) await delay(20);
  assert.equal(lookups, 1);
  assert.deepEqual(boardRequests(app), [{ kind: "save", org: "studio", request: JSON.parse(body) }]);
});
