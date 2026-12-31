import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter, once } from "node:events";
import fs from "node:fs";
import http from "node:http";
import { syncBuiltinESMExports } from "node:module";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { PassThrough } from "node:stream";
import { setTimeout as delay } from "node:timers/promises";
import test from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";
import { liveOrganizationRegistries } from "../server/liveDataPlugin.ts";
import samplePlugin from "../server/samplePlugin.ts";
import showcasePlugin from "../server/showcasePlugin.ts";

const sha = letter => letter.repeat(64);
const [GAME, OLDER, BIG, PICKED, IMAGE, NOT_STORED, MISSING, STUDIO, DAMAGED, UNLISTED] = [..."abcdef0123"].map(sha);
const script = Buffer.from(Array.from({ length: 200_000 }, (_, index) => index % 251));
const page = "<!doctype html><script src=js/app.js></script>";

// Writes the saved format by hand, so the server is tested against the agreed layout.
function container(files, { magic = "RRSAMPLE1\n", header, tail = "" } = {}) {
  const parts = Object.entries(files).map(([name, body]) => [name, Buffer.from(body)]);
  header ??= JSON.stringify({ entry: "index.html", files: parts.map(([name, body]) => [name, body.length]) });
  return Buffer.concat([Buffer.from(magic), Buffer.from(header), Buffer.from("\n"), ...parts.map(([, body]) => body), Buffer.from(tail)]);
}
const gameFiles = { "a b#ü.txt": "odd but fine", "empty.txt": "", "index.html": page, "js/app.js": script, "x.unknown": "?" };

function writeStore(data, items) {
  const media = path.join(data, "previews", "media");
  fs.mkdirSync(media, { recursive: true });
  fs.writeFileSync(path.join(data, "previews", "index.json"), JSON.stringify({ schema: 1, items }));
  return media;
}

function store(t) {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "rr-sample-")));
  t.after(() => fs.rmSync(root, { recursive: true, force: true, maxRetries: 5 }));
  const version = (id, extra = {}) => ({ sha: id, ext: "sample", thumb: false, stored: true, ...extra });
  const item = (id, versions, extra = {}) => ({ id, source: "shared", kind: "sample", versions, ...extra });
  const media = writeStore(path.join(root, "data"), [
    item("v-game", [version(OLDER), version(GAME)]), item("v-big", [version(BIG)]),
    item("v-picked", [version(PICKED)], { source: "auto" }), item("v-image", [version(IMAGE, { ext: "png" })], { kind: "image" }),
    item("v-odd", [version(GAME, { ext: "png" })]), item("v-odd-kind", [version(GAME)], { kind: "image" }),
    item("v-gone", [version(NOT_STORED, { stored: false }), version(MISSING)]), item("v-damaged", [version(DAMAGED)]),
  ]);
  for (const id of [PICKED, NOT_STORED, UNLISTED]) fs.writeFileSync(path.join(media, `${id}.sample`), container({ "index.html": "private" }));
  fs.writeFileSync(path.join(media, `${IMAGE}.png`), container({ "index.html": "private" }));
  fs.writeFileSync(path.join(media, `${GAME}.sample`), container(gameFiles));
  fs.writeFileSync(path.join(media, `${OLDER}.sample`), container({ "index.html": "older" }));
  fs.writeFileSync(path.join(media, `${BIG}.sample`), container({ "index.html": page, "big.bin": Buffer.alloc(15_000_000) }));
  const studio = writeStore(path.join(root, "orgs", "studio", "data"), [item("v-studio", [version(STUDIO)])]);
  fs.writeFileSync(path.join(studio, `${STUDIO}.sample`), container({ "index.html": "studio" }));
  return { root, media };
}

const request = ({ host = "127.0.0.1", port, path: target, method = "GET", headers, body, setHost = true }) => new Promise((resolve, reject) => {
  const req = http.request({ host, port, path: target, method, headers, setHost, agent: false }, res => {
    const chunks = [];
    res.on("data", chunk => chunks.push(chunk));
    res.on("error", reject);
    res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
  });
  req.on("error", reject);
  req.end(body);
});
const refused = address => request(address).then(() => false, error => error.code === "ECONNREFUSED");

// Real HTTP and files. Only the Python workers are replaced.
async function setup(t, { host = "127.0.0.1", remote } = {}) {
  const files = store(t);
  const mocked = t.mock.method(childProcess, "spawn", () => {
    const child = Object.assign(new EventEmitter(), { stdin: new EventEmitter(), stdout: new PassThrough(), stderr: new PassThrough(), kill() {} });
    child.stdin.write = () => {};
    return child;
  });
  syncBuiltinESMExports();
  // Every sample server opened during the test.
  const opened = [];
  const listen = net.Server.prototype.listen;
  t.mock.method(net.Server.prototype, "listen", function (...args) {
    if (args[0]?.exclusive) opened.push({ host: args[0].host, server: this });
    return listen.apply(this, args);
  });
  const printed = [];
  for (const name of ["log", "warn", "error"]) t.mock.method(console, name, (...text) => printed.push(text.join(" ")));
  const handlers = [];
  const vite = { httpServer: new EventEmitter(), middlewares: { use: handler => handlers.push(handler) } };
  liveOrganizationRegistries.set(vite, async () => [{ id: "studio" }]);
  const plugins = [authoringPlugin(), showcasePlugin(files.root), samplePlugin(files.root)];
  for (const plugin of plugins) plugin.configResolved({ server: { host } });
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
    mocked.mock.restore();
    syncBuiltinESMExports();
  });
  const send = async (body, { org = "default", headers, method = "POST", url = `/api/orgs/${org}/author/sample`, name = "127.0.0.1" } = {}) => {
    const reply = await request({ port, path: url, method, body: typeof body === "string" ? body : JSON.stringify(body),
      headers: { "content-type": "application/json", authorization: "Bearer " + token, host: `${name}:${port}`, origin: `http://${name}:${port}`, ...headers } });
    return { status: reply.status, ...JSON.parse(String(reply.body) || "{}") };
  };
  const run = async (id = "v-game", version = GAME, options) => {
    const reply = await send({ action: "run", id, sha: version }, options);
    if (reply.status !== 200) return reply;
    const url = new URL(reply.url);
    // Asks this run's server, at its own address unless the test changes something.
    const get = (target = "", { headers, ...rest } = {}) => request({ port: Number(url.port), path: url.pathname + target,
      headers: { host: url.host, ...headers }, ...rest });
    return { ...reply, address: url, get, file: (name, options) => get("files/" + name, options) };
  };
  return { ...files, vite, port, opened, printed, send, run, plugins };
}

const every = {
  "connection-allowlist": "(response-origin)", "access-control-allow-origin": "null", "x-content-type-options": "nosniff",
  "x-dns-prefetch-control": "off", "referrer-policy": "no-referrer", "cache-control": "no-store",
};
function checkHeaders(reply, label) {
  for (const [name, value] of Object.entries(every)) assert.equal(reply.headers[name], value, `${label}: ${name}`);
  for (const feature of ["camera", "microphone", "geolocation", "display-capture", "usb", "serial", "hid", "clipboard-read", "clipboard-write", "payment", "fullscreen", "picture-in-picture"]) {
    assert.ok(reply.headers["permissions-policy"].split(", ").includes(`${feature}=()`), `${label}: ${feature}`);
  }
  assert.match(reply.headers["content-security-policy"], /^sandbox( allow-scripts)?; default-src /, label);
}

test("a run serves the page around the sample and the exact files, with every header", async t => {
  const app = await setup(t);
  const run = await app.run();
  assert.deepEqual(Object.keys(await app.send({ action: "run", id: "v-game", sha: GAME })).sort(), ["ok", "run", "status", "url"]);
  const current = await app.run();
  assert.match(current.address.pathname, /^\/[\w-]{43}\/$/, "256 random bits");
  assert.ok(!current.url.includes(current.run), "the run's name does not give away its address");
  assert.notEqual(run.url, current.url);
  const base = current.url + "files/";

  const wrapper = await current.get();
  assert.equal(wrapper.status, 200);
  checkHeaders(wrapper, "page around the sample");
  assert.equal(wrapper.headers["content-security-policy"], "sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; " +
    `frame-src ${base}; frame-ancestors http://127.0.0.1:${app.port}`);
  const html = String(wrapper.body);
  assert.equal(html.match(/<iframe/g).length, 1);
  assert.ok(html.includes(`sandbox="allow-scripts" allow="" referrerpolicy="no-referrer" src="${base}index.html"`));
  assert.doesNotMatch(html, /<script/);

  for (const [name, type] of [["index.html", "text/html; charset=utf-8"], ["js/app.js", "text/javascript; charset=utf-8"],
    ["a b#ü.txt", "text/plain; charset=utf-8"], ["empty.txt", "text/plain; charset=utf-8"], ["x.unknown", "application/octet-stream"]]) {
    const reply = await current.file(name.split("/").map(encodeURIComponent).join("/") + "?v=1");
    assert.equal(reply.status, 200, name);
    assert.ok(reply.body.equals(Buffer.from(gameFiles[name])), name);
    assert.deepEqual([reply.headers["content-type"], reply.headers["content-length"]], [type, String(gameFiles[name].length)], name);
    checkHeaders(reply, name);
    assert.equal(reply.headers["content-security-policy"], `sandbox allow-scripts; default-src ${base} 'unsafe-inline' 'unsafe-eval' data: blob:; ` +
      `connect-src ${base} data: blob:; frame-src 'none'; object-src 'none'; form-action 'none'; base-uri ${base}`);
  }
  const head = await current.file("js/app.js", { method: "HEAD" });
  assert.deepEqual([head.status, head.headers["content-length"], head.body.length], [200, String(script.length), 0]);
  checkHeaders(head, "HEAD");
  assert.deepEqual(app.printed, []);
});

test("parts of a file never reach into the file beside it", async t => {
  const run = await (await setup(t)).run();
  const size = script.length;
  for (const [range, start, end] of [["bytes=0-", 0, size - 1], ["bytes=10-19", 10, 19], [`bytes=${size - 5}-${size + 100}`, size - 5, size - 1], ["bytes=-7", size - 7, size - 1]]) {
    const part = await run.file("js/app.js", { headers: { range } });
    assert.deepEqual([part.status, part.headers["content-range"], part.headers["content-length"]],
      [206, `bytes ${start}-${end}/${size}`, String(end - start + 1)], range);
    assert.ok(part.body.equals(script.subarray(start, end + 1)), range);
    checkHeaders(part, range);
  }
  const past = await run.file("js/app.js", { headers: { range: `bytes=${size}-` } });
  assert.deepEqual([past.status, past.headers["content-range"], past.body.length], [416, `bytes */${size}`, 0]);
  checkHeaders(past, "416");
  assert.equal((await run.file("empty.txt", { headers: { range: "bytes=-5" } })).status, 200);
});

test("the dashboard's own address never serves a sample", async t => {
  const app = await setup(t);
  const run = await app.run();
  const headers = { host: `127.0.0.1:${app.port}` };
  for (const id of [GAME, OLDER, PICKED]) {
    for (const suffix of ["", "/thumb"]) {
      const reply = await request({ port: app.port, path: `/api/orgs/default/previews/${id}${suffix}`, headers });
      assert.deepEqual([reply.status, reply.body.length], [404, 0]);
    }
  }
  for (const target of [run.address.pathname, run.address.pathname + "files/index.html"]) {
    const reply = await request({ port: app.port, path: target, headers });
    assert.deepEqual([reply.status, reply.body.length], [299, 0], "nothing on the dashboard answers this");
  }
  assert.notEqual(Number(run.address.port), app.port);
});

test("a run needs the Studio token, this origin, this host and a proper request", async t => {
  const app = await setup(t);
  const good = { action: "run", id: "v-game", sha: GAME };
  const status = async (body, options) => (await app.send(body, options)).status;
  assert.equal(await status(good, { headers: { authorization: "" } }), 401);
  assert.equal(await status(good, { headers: { authorization: "Bearer " + "0".repeat(64) } }), 401);
  for (const headers of [{ origin: "https://other.invalid" }, { origin: "null" }, { origin: "http://127.0.0.1:1" }, { origin: `http://localhost:${app.port}` },
    { host: "other.invalid" }, { "sec-fetch-site": "cross-site" }, { "x-forwarded-for": "192.0.2.1" }, { forwarded: "for=192.0.2.1" }]) {
    assert.equal(await status(good, { headers }), 403, JSON.stringify(headers));
  }
  assert.equal(await status(undefined, { method: "GET" }), 404);
  assert.equal(await status(good, { url: "/api/author/sample" }), 404);
  assert.equal(await status(good, { headers: { "content-type": "text/plain" } }), 415);
  for (const body of ["[", "[]", "null", { action: "open" }, {}]) assert.equal(await status(body), 400);
  assert.equal(await status(" ".repeat(16 * 1024 + 1)), 413);
  assert.equal(app.opened.length, 0, "none of these opened a server");
  assert.equal(await status(good), 200);
});

test("there is no sample server when the dashboard is open to the network", async t => {
  const good = { action: "run", id: "v-game", sha: GAME };
  for (const options of [{ host: "0.0.0.0" }, { host: true }, { host: "192.0.2.1" }, { remote: "192.0.2.1" }]) {
    const app = await setup(t, options);
    assert.equal((await app.send(good)).status, 403, JSON.stringify(options));
    assert.equal(app.opened.length, 0);
  }
  const app = await setup(t);
  t.after(() => { delete process.env.RR_DASHBOARD_HOST; });
  process.env.RR_DASHBOARD_HOST = "192.0.2.1";
  assert.equal((await app.send(good)).status, 403);
  assert.equal(app.opened.length, 0);
  // Not even without the checks of the Studio route.
  const { sampleRunners } = await import("../server/projectBoardPlugin.ts");
  const vite = { httpServer: new EventEmitter(), middlewares: { use() {} } };
  const plugin = samplePlugin("unused");
  plugin.configResolved({ server: { host: "0.0.0.0" } });
  plugin.configureServer(vite);
  assert.equal(sampleRunners.has(vite), false);
});

test("only a saved, shared sample of that organization and version runs", async t => {
  const app = await setup(t);
  for (const [id, version, org] of [["v-picked", PICKED], ["v-image", IMAGE], ["v-odd", GAME], ["v-odd-kind", GAME], ["v-gone", NOT_STORED], ["v-gone", MISSING], ["v-game", BIG], ["v-game", UNLISTED],
    ["v-none", GAME], ["v-studio", STUDIO], ["v-game", GAME, "studio"], ["v-game", GAME.toUpperCase()], ["v-game", "../index"], [["v-game"], GAME], [null, null]]) {
    const reply = await app.run(id, version, { org });
    assert.deepEqual([reply.status, reply.error], [400, "This sample is no longer saved."], `${id} ${version}`);
  }
  assert.equal((await app.run("v-game", GAME, { org: "missing" })).status, 404);
  assert.equal(app.opened.length, 0);
  assert.equal(String((await (await app.run("v-studio", STUDIO, { org: "studio" })).file("index.html")).body), "studio");
  assert.equal(String((await (await app.run("v-game", OLDER)).file("index.html")).body), "older");

  // A link in place of the saved file, and an index that can't be read.
  const file = path.join(app.media, `${GAME}.sample`);
  fs.renameSync(file, file + ".kept");
  fs.linkSync(file + ".kept", file);
  assert.equal((await app.run()).status, 400);
  fs.rmSync(file);
  fs.renameSync(file + ".kept", file);
  assert.equal((await app.run()).status, 200);
  for (const text of ["{", "null", '{"items":[null]}', '{"items":[{"id":"v-game","kind":"sample","source":"shared"}]}']) {
    fs.writeFileSync(path.join(app.media, "..", "index.json"), text);
    assert.equal((await app.run()).status, 400, text);
  }
});

test("a new run and a stop end the address before them at once", async t => {
  const app = await setup(t);
  const first = await app.run();
  assert.equal((await first.get()).status, 200);
  const second = await app.run("v-game", OLDER);
  assert.notEqual(first.address.pathname, second.address.pathname);
  assert.equal(first.address.port, second.address.port, "one server is enough");
  for (const target of ["", "files/index.html"]) assert.equal((await first.get(target)).status, 404);
  assert.equal(String((await second.file("index.html")).body), "older");
  // The replaced tab says goodbye late. That must not end the sample that replaced it.
  assert.equal((await app.send({ action: "stop", run: first.run })).status, 200);
  assert.equal((await second.get()).status, 200);
  assert.equal((await app.send({ action: "stop", run: second.run })).status, 200);
  for (const target of ["", "files/index.html"]) {
    const reply = await second.get(target);
    assert.deepEqual([reply.status, reply.body.length], [403, 0]);
    checkHeaders(reply, "stopped");
  }
  assert.equal((await app.send({ action: "stop", run: second.run })).status, 200, "stopping twice is fine");
  // Runs started together leave one behind.
  const together = await Promise.all([app.run(), app.run(), app.run()]);
  assert.deepEqual((await Promise.all(together.map(run => run.get()))).map(reply => reply.status), [404, 404, 200]);
});

test("a stop cuts off a file that is still being sent", async t => {
  const app = await setup(t);
  const run = await app.run("v-big", BIG);
  const idle = net.connect(Number(run.address.port), "127.0.0.1").on("error", () => {});
  await once(idle, "connect");
  const ended = once(idle, "close", { signal: AbortSignal.timeout(3000) });
  idle.resume().write(`GET ${run.address.pathname} HTTP/1.1\r\nHost: ${run.address.host}\r\n\r\n`);
  await once(idle, "data");
  const outcome = new Promise(resolve => {
    const req = http.get({ host: "127.0.0.1", port: run.address.port, path: run.address.pathname + "files/big.bin", headers: { host: run.address.host }, agent: false }, res => {
      let size = 0;
      res.once("data", () => {
        res.pause();
        void app.send({ action: "stop", run: run.run }).then(() => res.resume());
      });
      res.on("data", chunk => { size += chunk.length; });
      res.on("error", () => {});
      res.on("close", () => resolve({ size, complete: res.complete }));
    });
    req.on("error", () => {});
  });
  const { size, complete } = await outcome;
  assert.equal(complete, false);
  await ended;
  assert.ok(size < 15_000_000);
  // The file is closed again, so it can be replaced and removed.
  fs.rmSync(path.join(app.media, `${BIG}.sample`));
  assert.equal((await app.run()).status, 200);
});

test("every other request is refused with all headers and without the address", async t => {
  const app = await setup(t);
  const run = await app.run();
  const token = run.address.pathname.slice(1, -1);
  const own = `/${token}/`;
  const raw = (target, options = {}) => run.get("", { path: target, ...options });
  const flipped = (token[0] === "A" ? "B" : "A") + token.slice(1);
  const cases = [
    ["no address", 404, raw("/")], ["wrong address", 404, raw(`/${flipped}/`)], ["wrong address, real file", 404, raw(`/${flipped}/files/index.html`)],
    ["short address", 404, raw(`/${token.slice(0, -1)}/`)], ["no slash", 404, raw(`/${token}`)], ["double slash", 404, raw(`/${own}`)],
    ["whole address", 404, raw(run.url)], ["odd address", 404, raw("*", { method: "GET" })],
    ["other host", 403, run.get("", { headers: { host: "other.invalid" } })],
    ["other name for this computer", 403, run.get("", { headers: { host: `127.0.0.1:${run.address.port}` } })],
    ["host without port", 403, run.get("", { headers: { host: "localhost" } })],
    ["no host", 403, request({ port: run.address.port, path: own, setHost: false })],
    ["forwarded", 403, run.get("", { headers: { forwarded: "for=192.0.2.1" } })],
    ["forwarded for", 403, run.get("", { headers: { "x-forwarded-for": "127.0.0.1" } })],
    ["opened as a page", 403, run.get("", { headers: { "sec-fetch-dest": "document" } })],
    ["file opened as a page", 403, run.file("index.html", { headers: { "sec-fetch-dest": "document" } })],
    ["unknown expectation", 403, run.get("", { headers: { expect: "something", host: "other.invalid" } })],
    ...["POST", "PUT", "DELETE", "OPTIONS", "PATCH"].map(method => [method, 405, run.file("index.html", { method })]),
    ...["", "missing.js", "INDEX.HTML", "index.html/", "js", "js/", "js//app.js", "../index.html", "..%2findex.html", "%2e%2e/index.html", "js/../index.html",
      "js%2f..%2findex.html", "%252e%252e%252findex.html", "js%252fapp.js", "js%5capp.js", "index.html%00", "%", "%ff", "__proto__", "constructor"]
      .map(name => ["file " + name, 404, run.file(name)]),
    ["beside the files", 404, run.get("index.html")], ["files without slash", 404, run.get("files")],
  ];
  for (const [label, status, pending] of cases) {
    const reply = await pending;
    assert.deepEqual([reply.status, reply.body.length], [status, 0], label);
    checkHeaders(reply, label);
    if (!label.startsWith("file") && !["no slash", "beside the files"].includes(label)) assert.ok(!JSON.stringify(reply.headers).includes(token), label);
  }
  // Bytes that are not HTTP get no reply at all.
  const socket = net.connect(Number(run.address.port), "127.0.0.1");
  const received = [];
  socket.on("data", chunk => received.push(chunk)).on("error", () => {});
  socket.write("nonsense\r\n\r\n");
  await once(socket, "close");
  assert.equal(received.length, 0);
  assert.equal((await run.get()).status, 200);
  assert.deepEqual(app.printed, []);
});

test("damaged or lying containers are refused and leave the running sample alone", async t => {
  const app = await setup(t);
  const running = await app.run();
  const file = path.join(app.media, `${DAMAGED}.sample`);
  const files = { "index.html": "hello", "z.js": "1" };
  const header = value => container(files, { header: typeof value === "string" ? value : JSON.stringify(value) });
  const list = entries => header({ entry: "index.html", files: entries });
  const good = container(files);
  const longest = JSON.stringify({ entry: "index.html", files: [["index.html", 1]] }).padEnd(256 * 1024);
  const broken = {
    "one byte": "R", "other format": container(files, { magic: "RRSAMPLE2\n" }), "cut short": good.subarray(0, -1), "header only": good.subarray(0, 30),
    "extra bytes": container(files, { tail: "x" }), "no line end": Buffer.from("RRSAMPLE1\n{}"), "not JSON": header("{"), "null": header("null"), "a list": header("[]"),
    "not text": Buffer.concat([Buffer.from("RRSAMPLE1\n"), Buffer.from([0xff]), Buffer.from("\n")]),
    "long header": container({ "index.html": "x" }, { header: longest + " " }),
    "extra field": header({ entry: "index.html", files: [["index.html", 5], ["z.js", 1]], more: 1 }), "no entry": header({ files: [["index.html", 6]] }),
    "entry not listed": header({ entry: "other.html", files: [["index.html", 5], ["z.js", 1]] }), "files not a list": header({ entry: "index.html", files: {} }),
    "size too large": list([["index.html", 5], ["z.js", 2]]), "size too small": list([["index.html", 5], ["z.js", 0]]),
    "negative size": list([["index.html", 7], ["z.js", -1]]), "size as text": list([["index.html", "6"]]), "fraction": list([["index.html", 5.5], ["z.js", 0.5]]),
    "huge size": list([["index.html", 2 ** 60]]), "same name twice": list([["index.html", 5], ["index.html", 1]]), "short pair": list([["index.html"]]), "null pair": list([null]), "long pair": list([["index.html", 6, 0]]),
    "size too big to count": header('{"entry":"index.html","files":[["index.html",1e999]]}'), "no size": list([["index.html", null], ["z.js", 6]]),
    "name not text": list([["index.html", 5], [7, 1]]), "entry not text": header({ entry: ["index.html"], files: [["index.html", 6]] }), "no files": list([]),
    "header lost": good.subarray(10), "zeros": Buffer.alloc(good.length), "cut in the header": Buffer.concat([good.subarray(0, 40), good.subarray(60)]),
    "one changed letter": Buffer.from(String(good).replace('"entry"', '"entri"')), "noise": Buffer.from(Array.from({ length: 5000 }, (_, index) => (index * 7919) % 256)),
    "too many files": list([["index.html", 6], ...Array.from({ length: 500 }, (_, index) => [`f${index}`, 0])]),
    ...Object.fromEntries(["", "/a", "a/", "a//b", "../a", "a/../b", ".", "./a", ".env", "a/.git", "a\\b", "a\nb", "a\u0000", "a\u2028", "\ud800"]
      .map(name => ["name " + JSON.stringify(name), list([["index.html", 5], [name, 1]])])),
  };
  for (const [label, bytes] of Object.entries(broken)) {
    fs.writeFileSync(file, bytes);
    const reply = await app.run("v-damaged", DAMAGED);
    assert.deepEqual([reply.status, reply.error], [400, "The saved sample is damaged. Ask the agent to share it again."], label);
  }
  fs.writeFileSync(file, "");
  assert.equal((await app.run("v-damaged", DAMAGED)).error, "This sample is no longer saved.", "empty");
  assert.equal((await running.get()).status, 200);
  fs.writeFileSync(file, container({ "index.html": "x" }, { header: longest }));
  assert.equal((await app.run("v-damaged", DAMAGED)).status, 200, "the longest header allowed");
  fs.writeFileSync(file, good);
  assert.equal(String((await (await app.run("v-damaged", DAMAGED)).file("z.js")).body), "1");
  assert.deepEqual(app.printed, []);
});

test("a file that shrinks during a run ends the reply instead of filling it up", async t => {
  const app = await setup(t);
  const run = await app.run();
  fs.truncateSync(path.join(app.media, `${GAME}.sample`), 1000);
  await assert.rejects(run.file("js/app.js"));
  assert.equal((await run.get()).status, 200);
  assert.deepEqual(app.printed, []);
});

test("the sample gets the other name for this computer", async t => {
  const app = await setup(t);
  for (const [name, other] of [["127.0.0.1", "localhost"], ["localhost", "127.0.0.1"]]) {
    const run = await app.run("v-game", GAME, { name });
    assert.equal(run.address.hostname, other);
    const { headers } = await run.get();
    assert.ok(headers["content-security-policy"].endsWith(`frame-ancestors http://${name}:${app.port}`));
  }
  const reply = await app.run("v-game", GAME, { name: "[::1]" });
  assert.deepEqual([reply.status, reply.error], [400, "To run samples, open the dashboard with localhost or 127.0.0.1 in the address."]);
});

test("both loopback addresses are held on one port, and only those", async t => {
  const probe = net.createServer();
  const ipv6 = await new Promise(resolve => probe.once("error", () => resolve(false)).listen(0, "::1", () => probe.close(() => resolve(true))));
  const app = await setup(t);
  const run = await app.run();
  assert.deepEqual(app.opened.map(entry => entry.host), ["127.0.0.1", "::1"]);
  assert.equal((await run.get()).status, 200);
  if (!ipv6) return t.diagnostic("This computer has no IPv6 loopback address.");
  assert.equal((await run.get("", { host: "::1" })).status, 200);
  assert.deepEqual(app.opened.map(({ server }) => [server.address().address, server.address().port]),
    [["127.0.0.1", Number(run.address.port)], ["::1", Number(run.address.port)]]);
});

// Answers the ::1 attempts with these errors, one after another, and lets the rest through.
function failIpv6(t, codes) {
  const listen = net.Server.prototype.listen;
  t.mock.method(net.Server.prototype, "listen", function (options, ...rest) {
    const code = options?.host === "::1" && codes.shift();
    if (!code) return listen.call(this, options, ...rest);
    process.nextTick(() => this.emit("error", Object.assign(new Error(code), { code })));
    return this;
  });
}

test("samples also run where IPv6 is missing", async t => {
  for (const code of ["EADDRNOTAVAIL", "EAFNOSUPPORT"]) {
    const app = await setup(t);
    failIpv6(t, [code]);
    assert.equal((await (await app.run()).get()).status, 200, code);
  }
});

test("a port that is taken on ::1 is given up for another one", async t => {
  const app = await setup(t);
  failIpv6(t, ["EADDRINUSE", "EADDRNOTAVAIL"]);
  const run = await app.run();
  assert.equal((await run.get()).status, 200);
  const [taken, used] = app.opened.map(({ server }) => server);
  assert.deepEqual([taken.listening, used.listening], [false, true]);

  // When no port is free on both, the error is plain and the next Run tries again.
  const other = await setup(t);
  failIpv6(t, Array(10).fill("EADDRINUSE"));
  const reply = await other.run();
  assert.deepEqual([reply.status, reply.error], [503, "Could not run this sample. Try again."]);
  assert.ok(other.opened.every(({ server }) => !server.listening));
  assert.equal((await other.run()).status, 200);
});

// As the records command does it: copy everything, then write the setting.
function copyRecords(root, home = path.join(root, "records")) {
  fs.mkdirSync(path.join(home, "default"), { recursive: true });
  fs.cpSync(path.join(root, "data"), path.join(home, "default", "data"), { recursive: true });
  fs.cpSync(path.join(root, "orgs"), path.join(home, "orgs"), { recursive: true });
  return home;
}
const setting = root => path.join(root, ".records-location.json");
const switchTo = (root, home) => fs.writeFileSync(setting(root), JSON.stringify({ tool: "realityrode-records", schema: 1, id: "0".repeat(32), home }));

test("samples run from a records folder outside the checkout, for every organization", async t => {
  const app = await setup(t);
  const home = copyRecords(app.root);
  switchTo(app.root, home);
  for (const folder of ["data", "orgs"]) fs.rmSync(path.join(app.root, folder), { recursive: true });
  assert.ok((await (await app.run()).file("js/app.js")).body.equals(script));
  assert.equal(String((await (await app.run("v-studio", STUDIO, { org: "studio" })).file("index.html")).body), "studio");
  assert.equal((await app.run("v-game", GAME, { org: "studio" })).status, 400);
  assert.deepEqual(app.printed, []);
});

test("a run ends when the records move, and nothing comes from the old place after that", async t => {
  const app = await setup(t);
  const run = await app.run();
  const home = copyRecords(app.root);
  assert.equal((await run.file("index.html")).status, 200, "the checkout still counts during the copy");
  // The item was removed in the new place. The original in the checkout still has it.
  fs.writeFileSync(path.join(home, "default", "data", "previews", "index.json"), JSON.stringify({ schema: 1, items: [] }));
  switchTo(app.root, home);
  for (const target of ["files/index.html", ""]) {
    const reply = await run.get(target);
    assert.deepEqual([reply.status, reply.body.length], [403, 0]);
    checkHeaders(reply, "after the move");
  }
  assert.equal((await app.run()).error, "This sample is no longer saved.");
  assert.equal((await app.send({ action: "stop", run: run.run })).status, 200, "a late stop is fine");
  assert.equal((await app.run("v-studio", STUDIO, { org: "studio" })).status, 200);
  // The original can be deleted, as nothing holds its files open.
  fs.rmSync(path.join(app.root, "data"), { recursive: true });
  // A move that is taken back ends the run from the new place as well.
  const second = await app.run("v-studio", STUDIO, { org: "studio" });
  fs.rmSync(setting(app.root));
  assert.equal((await second.get()).status, 403);
  assert.equal(String((await (await app.run("v-studio", STUDIO, { org: "studio" })).file("index.html")).body), "studio");
  assert.deepEqual(app.printed, []);
});

test("a move that finishes while a sample is starting refuses that start", async t => {
  const app = await setup(t);
  const running = await app.run();
  const home = copyRecords(app.root);
  const read = fs.promises.readFile;
  let moves = 1;
  t.mock.method(fs.promises, "readFile", async (...args) => {
    const text = await read(...args);
    if (moves && String(args[0]).endsWith("index.json")) {
      moves -= 1;
      switchTo(app.root, home);
    }
    return text;
  });
  syncBuiltinESMExports();
  t.after(syncBuiltinESMExports);
  const reply = await app.run();
  assert.deepEqual([reply.status, reply.error], [400, "Your records were just moved. Refresh the page and run the sample again."]);
  assert.equal(moves, 0);
  assert.equal((await running.get()).status, 403);
  assert.equal((await (await app.run()).get()).status, 200, "the next Run uses the new place");
  fs.rmSync(path.join(app.root, "data"), { recursive: true });
});

test("a records folder that can't be found never brings back the original", async t => {
  const app = await setup(t);
  const home = copyRecords(app.root);
  switchTo(app.root, home);
  const run = await app.run();
  const image = () => request({ port: app.port, path: `/api/orgs/default/previews/${IMAGE}`, headers: { host: `127.0.0.1:${app.port}` } });
  assert.equal((await image()).status, 200);
  const broken = [() => switchTo(app.root, path.join(app.root, "gone")), () => switchTo(app.root, "records"),
    ...["", "{", "null", "[]", "{}"].map(text => () => fs.writeFileSync(setting(app.root), text)),
    () => { fs.rmSync(setting(app.root)); fs.mkdirSync(setting(app.root)); }];
  for (const [index, change] of broken.entries()) {
    change();
    assert.equal((await run.get()).status, 403, `case ${index}`);
    const reply = await app.run();
    assert.deepEqual([reply.status, reply.error],
      [400, "The folder with your records can't be opened. If it is on another drive, connect that drive. Then try again."], `case ${index}`);
    assert.equal((await image()).status, 404, `case ${index}: pictures`);
  }
  fs.rmdirSync(setting(app.root));
  switchTo(app.root, home);
  assert.equal((await app.run()).status, 200, "it works again once the folder is back");
  assert.deepEqual(app.printed, []);
});

test("the sample server closes with the dashboard", async t => {
  const app = await setup(t);
  const run = await app.run();
  const port = Number(run.address.port);
  const idle = net.connect(port, "127.0.0.1").on("error", () => {});
  await once(idle, "connect");
  const starting = app.run();
  app.vite.httpServer.emit("close");
  await starting.catch(() => {});
  for (let waited = 0; waited < 100 && app.opened.some(({ server }) => server.listening); waited += 1) await delay(10);
  assert.ok(app.opened.length && app.opened.every(({ server }) => !server.listening));
  assert.equal(await refused({ port, path: "/" }), true);
  assert.equal((await app.run()).status, 503);
  // Also by way of the plugin's own end, as on a restart.
  const second = await setup(t);
  await second.run();
  second.plugins[2].closeBundle();
  for (let waited = 0; waited < 100 && second.opened.some(({ server }) => server.listening); waited += 1) await delay(10);
  assert.ok(second.opened.every(({ server }) => !server.listening));
});
