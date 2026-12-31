import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter, once } from "node:events";
import fs from "node:fs";
import http from "node:http";
import { syncBuiltinESMExports } from "node:module";
import os from "node:os";
import path from "node:path";
import { PassThrough } from "node:stream";
import { setImmediate as nextTurn, setTimeout as delay } from "node:timers/promises";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { build, resolveConfig } from "vite";
import authoringPlugin from "../server/authoringPlugin.ts";
import { liveOrganizationRegistries } from "../server/liveDataPlugin.ts";
import projectBoardPlugin from "../server/projectBoardPlugin.ts";
import showcasePlugin, { byteRange } from "../server/showcasePlugin.ts";

const sha = letter => letter.repeat(64);
const [IMAGE, VIDEO, UNLISTED, NOT_STORED, LINKED, ODD, STUDIO, MISSING] = [..."abcdef01"].map(sha);
const png = Buffer.from("fixture image bytes");
const video = Buffer.from(Array.from({ length: 300_000 }, (_, index) => index % 251));
const ok = data => ({ ok: true, data });
const settle = async () => { for (let turn = 0; turn < 20; turn += 1) await nextTurn(); };

function writeStore(data, versions) {
  const media = path.join(data, "previews", "media");
  fs.mkdirSync(media, { recursive: true });
  fs.writeFileSync(path.join(data, "previews", "index.json"), JSON.stringify({
    schema: 1, settings: { excluded_folders: [] }, items: [{ id: "v-1", versions }],
  }));
  return media;
}

function store(t) {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "rr-showcase-")));
  t.after(() => fs.rmSync(root, { recursive: true, force: true, maxRetries: 5 }));
  const entry = (id, ext, extra = {}) => ({ sha: id, ext, thumb: false, stored: true, ...extra });
  const media = writeStore(path.join(root, "data"), [
    entry(IMAGE, "png", { thumb: true }), entry(VIDEO, "mp4"), entry(NOT_STORED, "png", { stored: false }),
    entry(LINKED, "png"), entry(ODD, "svg"), entry(MISSING, "png"), entry("../../secret", "png"),
  ]);
  fs.writeFileSync(path.join(media, `${IMAGE}.png`), png);
  fs.writeFileSync(path.join(media, `${IMAGE}.thumb.webp`), "thumb");
  fs.writeFileSync(path.join(media, `${VIDEO}.mp4`), video);
  for (const id of [UNLISTED, NOT_STORED]) fs.writeFileSync(path.join(media, `${id}.png`), "private");
  fs.writeFileSync(path.join(media, `${ODD}.svg`), "<svg/>");
  fs.writeFileSync(path.join(root, "secret.png"), "private");
  const studio = writeStore(path.join(root, "orgs", "studio", "data"), [entry(STUDIO, "png")]);
  fs.writeFileSync(path.join(studio, `${STUDIO}.png`), "studio");
  return { root, media };
}

// Real HTTP and files. Only the Python workers are replaced.
async function setup(t, { answer = () => ok({ more: false }), host = "127.0.0.1", root = "unused", remote } = {}) {
  const requests = [];
  const spawns = [];
  const mocked = t.mock.method(childProcess, "spawn", (_exe, args, options) => {
    const child = Object.assign(new EventEmitter(), {
      stdin: new EventEmitter(), stdout: new PassThrough(), stderr: new PassThrough(), kill() {},
    });
    spawns.push({ args, options });
    child.stdin.write = line => {
      const request = JSON.parse(line);
      requests.push({ ...request, module: args.at(-2), worker: spawns.findIndex(entry => entry.child === child) });
      Promise.resolve(answer(request)).then(reply => child.stdout.write(JSON.stringify(reply) + "\n"));
    };
    spawns.at(-1).child = child;
    return child;
  });
  syncBuiltinESMExports();
  const warnings = [];
  t.mock.method(console, "warn", text => warnings.push(text));
  process.env.RR_WORKFLOW_OPERATOR_TOKEN = "fixture-operator";
  const handlers = [];
  const vite = { httpServer: new EventEmitter(), middlewares: { use: handler => handlers.push(handler) } };
  liveOrganizationRegistries.set(vite, async () => [{ id: "studio" }]);
  const plugins = [authoringPlugin(), projectBoardPlugin(), showcasePlugin(root)];
  for (const plugin of plugins) plugin.configResolved?.({ server: { host } });
  const token = plugins[0].transformIndexHtml("").tags?.[0].attrs.content;
  for (const plugin of plugins) plugin.configureServer(vite);
  const server = http.createServer((req, res) => {
    if (remote) Object.defineProperty(req, "socket", { value: { remoteAddress: remote } });
    let position = 0;
    const next = () => {
      const handler = handlers[position++];
      if (handler) return handler(req, res, next);
      res.statusCode = 299;
      res.end();
    };
    void next();
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const { port } = server.address();
  t.after(() => {
    vite.httpServer.emit("close");
    server.closeAllConnections();
    server.close();
    delete process.env.RR_WORKFLOW_OPERATOR_TOKEN;
    mocked.mock.restore();
    syncBuiltinESMExports();
  });
  const call = (url, { method = "GET", headers = {}, body } = {}) => new Promise((resolve, reject) => {
    const req = http.request({ host: "127.0.0.1", port, path: url, method, headers, agent: false }, res => {
      const chunks = [];
      res.on("data", chunk => chunks.push(chunk));
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
    });
    req.on("error", reject);
    req.end(body);
  });
  return {
    requests, spawns, warnings, port, call,
    get: (id, headers, suffix = "", org = "default") => call(`/api/orgs/${org}/previews/${id}${suffix}`, { headers }),
    save: ({ url = "/api/orgs/default/author/showcase", body, headers, authorized = true, ...rest } = {}) => call(url, {
      method: "POST", body, ...rest,
      headers: { "content-type": "application/json", ...(authorized && { authorization: "Bearer " + token }), ...headers },
    }),
    pickups: () => requests.filter(request => request.kind === "pickup").map(request => request.org),
  };
}

test("saved files are served with fixed types and headers that keep them inert", async t => {
  const app = await setup(t, store(t));
  const image = await app.get(IMAGE, { "sec-fetch-site": "same-origin" });
  assert.deepEqual([image.status, image.body], [200, png]);
  for (const [name, value] of Object.entries({
    "content-type": "image/png", "content-length": String(png.length), "x-content-type-options": "nosniff",
    "content-security-policy": "sandbox; default-src 'none'", "cross-origin-resource-policy": "same-origin",
    "content-disposition": "inline", "cache-control": "private, no-cache", etag: `"${IMAGE}"`, "accept-ranges": "bytes",
  })) assert.equal(image.headers[name], value, name);
  const thumb = await app.get(IMAGE, {}, "/thumb");
  assert.deepEqual([thumb.status, String(thumb.body), thumb.headers["content-type"]], [200, "thumb", "image/webp"]);
  assert.equal(String((await app.get(STUDIO, {}, "", "studio")).body), "studio");
  const head = await app.call(`/api/orgs/default/previews/${VIDEO}`, { method: "HEAD" });
  assert.deepEqual([head.status, head.headers["content-length"], head.body.length], [200, String(video.length), 0]);
  assert.equal(app.requests.length, 0, "serving starts no process");
});

test("previews are read from the records folder after the owner moves the records", async t => {
  const { root } = store(t);
  const { get } = await setup(t, { root });
  assert.equal((await get(IMAGE)).status, 200);
  const home = path.join(root, "records");
  fs.mkdirSync(path.join(home, "default"), { recursive: true });
  fs.renameSync(path.join(root, "data"), path.join(home, "default", "data"));
  fs.renameSync(path.join(root, "orgs"), path.join(home, "orgs"));
  assert.equal((await get(IMAGE)).status, 404);
  fs.writeFileSync(path.join(root, ".records-location.json"), JSON.stringify({ home }));
  assert.deepEqual((await get(IMAGE)).body, png);
  assert.equal((await get(IMAGE, {}, "/thumb")).status, 200);
  assert.equal((await get(STUDIO, {}, "", "studio")).status, 200);
  assert.equal((await get(STUDIO)).status, 404);
});

test("only listed and stored hashes of that organization are served", async t => {
  const { root, media } = store(t);
  const app = await setup(t, { root });
  for (const id of [UNLISTED, NOT_STORED, ODD, MISSING, STUDIO, "abc", IMAGE.toUpperCase(), `${IMAGE}.png`, "", `${IMAGE}/`, `${IMAGE}/full`,
    "../index.json", "..%2findex.json", "%2e%2e%2f%2e%2e%2fsecret", `${IMAGE}%00`]) {
    const reply = await app.get(id);
    assert.deepEqual([reply.status, reply.body.length, reply.headers["cache-control"]], [404, 0, "no-store"], id);
  }
  assert.equal((await app.get(VIDEO, {}, "/thumb")).status, 404, "no thumbnail was saved");
  for (const org of ["missing", "Studio", "..", "studio%2f.."]) assert.equal((await app.get(STUDIO, {}, "", org)).status, 404, org);
  assert.equal((await app.get(IMAGE, {}, "", "studio")).status, 404);
  assert.equal((await app.call(`/api/orgs/default/previews/${IMAGE}`, { method: "POST" })).status, 404);

  // A change to the index counts at once, also when it can't be read.
  const index = path.join(media, "..", "index.json");
  const text = fs.readFileSync(index, "utf8");
  fs.writeFileSync(index, "{");
  assert.equal((await app.get(IMAGE)).status, 404);
  fs.writeFileSync(index, text.replaceAll(IMAGE, sha("9")));
  assert.equal((await app.get(IMAGE)).status, 404);
  fs.writeFileSync(index, text);
  assert.equal((await app.get(IMAGE)).status, 200);
});

test("a browser asks again each time, and a removed file is gone at once", async t => {
  const { root, media } = store(t);
  const app = await setup(t, { root });
  const etag = `"${IMAGE}"`;
  for (const value of [etag, `W/${etag}`, `"other", ${etag}`]) {
    const same = await app.get(IMAGE, { "if-none-match": value, range: "bytes=0-1" });
    assert.deepEqual([same.status, same.body.length, same.headers.etag, same.headers["cache-control"]], [304, 0, etag, "private, no-cache"]);
  }
  assert.equal((await app.get(IMAGE, { "if-none-match": `"${VIDEO}"` })).status, 200);
  assert.equal((await app.get(IMAGE, { "if-none-match": etag }, "/thumb")).status, 200);
  assert.equal((await app.get(IMAGE, { "if-none-match": etag, host: "other.invalid" })).status, 403);
  writeStore(path.join(media, "..", ".."), []);
  assert.equal((await app.get(IMAGE, { "if-none-match": etag })).status, 404);
});

test("links in the media folder, or in place of it, are refused", async t => {
  const { root, media } = store(t);
  const app = await setup(t, { root });
  const file = path.join(media, `${LINKED}.png`);
  fs.linkSync(path.join(root, "secret.png"), file);
  assert.equal((await app.get(LINKED)).status, 404, "hard link");
  fs.rmSync(file);
  try {
    fs.symlinkSync(path.join(root, "secret.png"), file);
    assert.equal((await app.get(LINKED)).status, 404, "symbolic link");
    fs.rmSync(file);
  } catch (error) {
    if (error.code !== "EPERM") throw error; // Windows can forbid file links.
  }
  fs.mkdirSync(file);
  assert.equal((await app.get(LINKED)).status, 404, "folder");
  fs.renameSync(media, path.join(root, "moved"));
  fs.symlinkSync(path.join(root, "moved"), media, "junction");
  assert.equal((await app.get(IMAGE)).status, 404, "linked media folder");
});

test("other sites, hosts and proxies are refused", async t => {
  const app = await setup(t, store(t));
  const own = `http://127.0.0.1:${app.port}`;
  for (const headers of [{ host: "other.invalid" }, { origin: "https://other.invalid" }, { origin: "null" },
    { origin: "http://127.0.0.1:1" }, { "sec-fetch-site": "cross-site" }, { "sec-fetch-site": "same-site" },
    { "x-forwarded-for": "192.0.2.1" }, { forwarded: "for=192.0.2.1" }]) {
    const reply = await app.get(IMAGE, headers);
    assert.deepEqual([reply.status, reply.body.length], [403, 0], JSON.stringify(headers));
  }
  for (const headers of [{ origin: own }, { "sec-fetch-site": "none" }]) assert.equal((await app.get(IMAGE, headers)).status, 200);
});

test("the address is off when the dashboard or the browser is not on this computer", async t => {
  const { root } = store(t);
  for (const options of [{ host: "0.0.0.0" }, { host: true }, { host: "192.0.2.1" }, { remote: "192.0.2.1" }, { remote: "::ffff:192.0.2.1" }]) {
    const app = await setup(t, { root, ...options });
    assert.equal((await app.get(IMAGE)).status, 404, JSON.stringify(options));
  }
  const app = await setup(t, { root });
  t.after(() => { delete process.env.RR_DASHBOARD_HOST; });
  process.env.RR_DASHBOARD_HOST = "192.0.2.1";
  assert.equal((await app.get(IMAGE)).status, 404);
  assert.equal((await app.get(IMAGE, { host: "192.0.2.1" })).status, 404);
});

test("the board, its lists and pickups are off for other computers, whatever Host they send", async t => {
  for (const options of [{ host: "0.0.0.0" }, { host: true }, { remote: "192.0.2.1" }, { remote: "::ffff:192.0.2.1" }]) {
    const app = await setup(t, options);
    for (const part of ["", "/needs", "/items?feature=f-1"]) {
      const reply = await app.call(`/api/orgs/default/projects${part}`, { headers: { host: "127.0.0.1:5173" } });
      assert.deepEqual([reply.status, reply.body.length], [404, 0], JSON.stringify(options) + part);
    }
    assert.equal(app.requests.length, 0);
  }
  const app = await setup(t);
  t.after(() => { delete process.env.RR_DASHBOARD_HOST; });
  process.env.RR_DASHBOARD_HOST = "192.0.2.1";
  assert.equal((await poll(app)).status, 404);
  assert.equal(app.requests.length, 0);
});

test("video is sent in the parts the player asks for", async t => {
  const app = await setup(t, store(t));
  const size = video.length;
  for (const [range, start, end] of [["bytes=0-", 0, size - 1], ["bytes=10-19", 10, 19], [`bytes=${size - 5}-${size + 100}`, size - 5, size - 1], ["bytes=-7", size - 7, size - 1]]) {
    const part = await app.get(VIDEO, { range });
    assert.equal(part.status, 206, range);
    assert.equal(part.headers["content-range"], `bytes ${start}-${end}/${size}`);
    assert.equal(part.headers["content-length"], String(end - start + 1));
    assert.ok(part.body.equals(video.subarray(start, end + 1)), range);
  }
  for (const range of [`bytes=${size}-`, "bytes=-0"]) {
    const refused = await app.get(VIDEO, { range });
    assert.deepEqual([refused.status, refused.headers["content-range"], refused.body.length], [416, `bytes */${size}`, 0], range);
  }
  for (const headers of [{ range: "bytes=0-1,5-6" }, { range: "lines=0-1" }, { range: "bytes=9-1" }, { range: "bytes=0-1", "if-range": '"old"' }]) {
    const whole = await app.get(VIDEO, headers);
    assert.deepEqual([whole.status, whole.body.length], [200, size], JSON.stringify(headers));
  }
  assert.equal(byteRange(undefined, 5), null);
});

test("the file is closed when the browser leaves in the middle", async t => {
  const { root, media } = store(t);
  fs.writeFileSync(path.join(media, `${VIDEO}.mp4`), Buffer.alloc(30_000_000));
  const prototype = Object.getPrototypeOf(await (async () => {
    const handle = await fs.promises.open(path.join(media, `${IMAGE}.png`));
    await handle.close();
    return handle;
  })());
  const app = await setup(t, { root });
  let created;
  const original = prototype.createReadStream;
  t.mock.method(prototype, "createReadStream", function (options) { return created = original.call(this, options); });
  await new Promise((resolve, reject) => {
    const req = http.get({ host: "127.0.0.1", port: app.port, path: `/api/orgs/default/previews/${VIDEO}`, agent: false }, res => {
      res.once("data", () => { req.destroy(); resolve(); });
      res.on("error", () => {});
    });
    req.on("error", reject);
  });
  for (let waited = 0; waited < 100 && !created.closed; waited += 1) await delay(20);
  assert.equal(created.closed, true);
  assert.ok(created.bytesRead < 30_000_000, "the rest was never read");
  assert.equal((await app.get(IMAGE)).status, 200);
});

const index = { version: "v1", revision: 0, projects: [], features: [] };
const board = answer => request => request.kind === "pickup" || request.kind === "save" ? answer(request) : ok(index);
const poll = (app, org = "default") => app.call(`/api/orgs/${org}/projects`);

test("a board poll starts a pickup without waiting for it, one at a time", async t => {
  const waiting = [];
  const app = await setup(t, { answer: board(() => new Promise(resolve => waiting.push(resolve))) });
  assert.equal((await poll(app)).status, 200);
  assert.equal((await poll(app, "studio")).status, 200);
  assert.deepEqual(app.pickups(), ["default"]);
  waiting.shift()(ok({ more: false }));
  await delay(20);
  assert.deepEqual(app.pickups(), ["default", "studio"]);
  const pickup = app.spawns.find(spawn => spawn.args.includes("pipeline.showcase"));
  assert.deepEqual(pickup.args, ["-B", "-P", "-m", "pipeline.showcase", "serve"]);
  assert.equal("RR_WORKFLOW_OPERATOR_TOKEN" in pickup.options.env, false);

  // The owner's choices don't wait for the pickup that is still running.
  const saving = app.save({ body: '{"action":"remove","id":"v-1"}' });
  for (let waited = 0; waited < 50 && waiting.length < 2; waited += 1) await delay(10);
  waiting.pop()(ok({ ok: true }));
  assert.equal((await saving).status, 200);
  assert.deepEqual(app.pickups(), ["default", "studio"]);
});

test("only the board itself starts pickups", async t => {
  const app = await setup(t, { answer: request => ok(request.kind === "index" ? { reading: { done: 1, total: 2 } } : { items: [] }) });
  for (const url of ["/projects", "/projects/needs", "/projects/items?feature=f-1"]) await app.call("/api/orgs/default" + url);
  await app.call("/api/orgs/default/projects", { headers: { host: "other.invalid" } });
  await poll(app, "missing");
  await delay(20);
  assert.deepEqual(app.pickups(), []);
});

test("pickups are spaced, continue while there is more and rest after a failure", async t => {
  // Drives the plugin directly, so the clock can be moved by hand.
  const { showcasePickups } = await import("../server/projectBoardPlugin.ts");
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 1_000_000 });
  const replies = [];
  let count = 0;
  const mocked = t.mock.method(childProcess, "spawn", () => {
    const child = Object.assign(new EventEmitter(), {
      stdin: new EventEmitter(), stdout: new PassThrough(), stderr: new PassThrough(), kill() {},
    });
    child.stdin.write = () => { count += 1; child.stdout.write(JSON.stringify(replies.shift() ?? ok({ more: false })) + "\n"); };
    return child;
  });
  syncBuiltinESMExports();
  const warnings = [];
  t.mock.method(console, "warn", text => warnings.push(text));
  const vite = { httpServer: new EventEmitter(), middlewares: { use() {} } };
  showcasePlugin("unused").configureServer(vite);
  t.after(() => { vite.httpServer.emit("close"); mocked.mock.restore(); syncBuiltinESMExports(); });
  const seen = async (elapsed, polled = true) => {
    t.mock.timers.tick(elapsed);
    if (polled) showcasePickups.get(vite)("default");
    await settle();
    return count;
  };
  assert.equal(await seen(0), 1);
  assert.equal(await seen(100), 1);
  assert.equal(await seen(4800), 1);
  assert.equal(await seen(100, false), 2, "a poll just before the pause ends is not lost");
  assert.equal(await seen(60_000, false), 2, "nothing runs once polling stops");
  replies.push(ok({ more: true }), ok({ more: true }));
  assert.equal(await seen(0), 3);
  assert.equal(await seen(100, false), 4);
  assert.equal(await seen(100, false), 5);
  assert.equal(await seen(1000, false), 5);
  replies.push({ ok: false, error: "private detail" }, { ok: false, error: "private detail" });
  assert.equal(await seen(5000), 6);
  for (let step = 0; step < 5; step += 1) assert.equal(await seen(5000), 6);
  assert.equal(await seen(5000), 7);
  assert.deepEqual(warnings, ["[rr-showcase] pickup_failed org=default"]);
});

test("no pickup step starts during a choice, and pickup goes on however the choice ends", async t => {
  const { showcasePickups, showcaseSavers } = await import("../server/projectBoardPlugin.ts");
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 1_000_000 });
  const steps = [];
  const choices = [];
  const mocked = t.mock.method(childProcess, "spawn", () => {
    const child = Object.assign(new EventEmitter(), {
      stdin: new EventEmitter(), stdout: new PassThrough(), stderr: new PassThrough(), kill() {},
    });
    child.stdin.write = line => {
      const { kind } = JSON.parse(line);
      (kind === "pickup" ? steps : choices).push(reply => child.stdout.write(JSON.stringify(reply) + "\n"));
    };
    return child;
  });
  syncBuiltinESMExports();
  t.mock.method(console, "warn", () => {});
  const vite = { httpServer: new EventEmitter(), middlewares: { use() {} } };
  showcasePlugin("unused").configureServer(vite);
  t.after(() => { vite.httpServer.emit("close"); mocked.mock.restore(); syncBuiltinESMExports(); });
  const poll = showcasePickups.get(vite);
  const choose = (org = "default") => showcaseSavers.get(vite)(org, { action: "remove", id: "v-1" })
    .then(reply => reply.ok, () => "failed");
  const after = async elapsed => { t.mock.timers.tick(elapsed); await settle(); return steps.length; };
  const more = ok({ more: true });

  // Two choices at once, made while a step is running. That step still counts.
  poll("default");
  assert.equal(await after(0), 1);
  const [first, second] = [choose(), choose("studio")];
  steps[0](more);
  assert.equal(await after(1000), 1);
  choices[0](ok({ ok: true }));
  assert.equal(await first, true);
  assert.equal(await after(1000), 1, "another organization's choice is still going");
  choices[1](ok({ ok: false, error: "No longer listed." }));
  assert.equal(await second, false);
  assert.equal(await after(0), 2);

  // A failed choice, made in the pause between two steps.
  steps[1](more);
  await settle();
  const failed = choose();
  assert.equal(await after(1000), 2, "the planned step waits as well");
  choices[2]({ ok: false, error: "private detail" });
  assert.equal(await failed, "failed");
  assert.equal(await after(0), 3);

  // A choice that never answers, while the page keeps polling.
  steps[2](more);
  await settle();
  const lost = choose();
  for (let step = 0; step < 5; step += 1) {
    assert.equal(await after(10_000), 3);
    poll("default");
  }
  await after(10_000);
  assert.equal(await lost, "failed");
  assert.equal(await after(0), 4);

  // Closing ends the open choice and starts nothing more.
  steps[3](more);
  await settle();
  const closing = choose();
  vite.httpServer.emit("close");
  assert.equal(await closing, "failed");
  assert.equal(await after(60_000), 4);
});

test("a failing pickup never reaches the board", async t => {
  const app = await setup(t, { answer: board(() => ({ ok: false, error: "private detail" })) });
  for (let count = 0; count < 3; count += 1) assert.deepEqual(JSON.parse((await poll(app)).body), index);
  assert.deepEqual(app.pickups(), ["default"]);
});

test("owner choices need the local token and a JSON object within 16 KB", async t => {
  const body = '{"action":"pin","id":"v-1","pinned":true}';
  const replies = [ok({ ok: true }), ok({ ok: false, error: "This is no longer listed." }), { ok: false, error: "private detail" }];
  const app = await setup(t, { answer: () => replies.shift() });
  const status = async options => (await app.save(options)).status;
  assert.equal(await status({ body, authorized: false }), 401);
  assert.equal(await status({ body, headers: { origin: "https://other.invalid" } }), 403);
  assert.equal(await status({ body, headers: { host: "other.invalid" } }), 403);
  assert.equal(await status({ method: "GET" }), 404);
  assert.equal(await status({ body, url: "/api/author/showcase" }), 404);
  assert.equal(await status({ body, url: "/api/orgs/missing/author/showcase" }), 404);
  assert.equal(await status({ body, headers: { "content-type": "text/plain" } }), 415);
  for (const bad of ["[", "[]", "null"]) assert.equal(await status({ body: bad }), 400);
  assert.equal(await status({ body: " ".repeat(16 * 1024 + 1) }), 413);
  assert.equal(app.requests.length, 0);

  assert.equal(await status({ body, url: "/api/orgs/studio/author/showcase" }), 200);
  assert.deepEqual(app.requests.map(({ kind, org, request, module }) => ({ kind, org, request, module })),
    [{ kind: "save", org: "studio", request: JSON.parse(body), module: "pipeline.showcase" }]);
  const refused = await app.save({ body });
  assert.deepEqual([refused.status, JSON.parse(refused.body).error], [400, "This is no longer listed."]);
  const failed = await app.save({ body });
  assert.deepEqual([failed.status, JSON.parse(failed.body).error], [503, "Could not save this change. Try again."]);
});

test("a build holds no previews and the development server can't reach the records folder", async t => {
  const root = fileURLToPath(new URL("../", import.meta.url));
  const config = await resolveConfig({ root, envFile: false, logLevel: "error" }, "serve");
  assert.equal(config.build.copyPublicDir, false);
  const repo = path.resolve(root, "..");
  for (const allowed of config.server.fs.allow) {
    const relative = path.relative(path.resolve(allowed), path.join(repo, "data"));
    assert.ok(relative.startsWith("..") || path.isAbsolute(relative), allowed);
  }
  const { output } = await build({ root, envFile: false, logLevel: "error", build: { write: false } });
  const media = output.map(file => file.fileName).filter(name => /\.(png|jpe?g|webp|gif|mp4|mov|webm|json)$/i.test(name));
  assert.deepEqual(media.sort(), ["reality-rode-logo.png", "reality-rode-mark.png"]);
  assert.ok(output.every(file => !/previews\/|[0-9a-f]{64}/.test(file.fileName)));
});
