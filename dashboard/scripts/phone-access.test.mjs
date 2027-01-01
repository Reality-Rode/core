import assert from "node:assert/strict";
import crypto from "node:crypto";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import https from "node:https";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import authoringPlugin, { draftScope } from "../server/authoringPlugin.ts";
import { homeAddresses, isHomeNetwork, phoneAccess } from "../server/phoneAccess.ts";
import { selfSignedCertificate } from "../server/phoneCertificate.ts";

const pages = fileURLToPath(new URL("../server/phone", import.meta.url));
const REVISION = "a".repeat(64);
const iPhone = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X)";

function proposal(id, extra = {}) {
  return {
    id, status: "staged", kind: "role", target_id: "role-" + id, target_relpath: `roles/role-${id}.md`, attach_roles: [], warnings: [],
    created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-02T00:00:00Z", author: "agent", summary: "About " + id,
    security_weakening_detected: false, ...extra,
  };
}
const reviewed = (item, extra = {}) => ({ ok: true, proposal: item, artifact_markdown: "text", diffs: { "a.md": "+new" }, warnings: [], ...extra });

async function setup(t, { details = {}, blockers = { runs: [], sessions: [] }, broken = [] } = {}) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "rr-phone-"));
  const file = path.join(folder, "settings", "phone.json");
  const clock = { now: Date.now() };
  const network = { addresses: ["127.0.0.1"] };
  const writes = [];
  const all = { one: reviewed(proposal("one"), { review_revision: REVISION }), ...details };
  const state = { all, blockers, onReview: undefined, built: [], asked: [], failBuild: false };
  const backend = {
    organizations: async () => [{ id: "default", name: "Default" }, { id: "rts-studio", name: "RTS Studio" }],
    data: async pathname => { state.asked.push(pathname); await state.onData?.(); return new Response('{"private":true}'); },
    build: async to => {
      state.built.push(to);
      if (state.failBuild) throw new Error("No build in " + to);
      fs.mkdirSync(path.join(to, "assets"));
      fs.writeFileSync(path.join(to, "index.html"), "<html><head></head><body>app</body></html>");
      fs.writeFileSync(path.join(to, "assets", "app-1.js"), "app()");
    },
    author: async (org, target, body) => {
      if (broken.includes(org)) throw new Error("Broken");
      if (target === "proposals?status=staged") return { proposals: org === "rts-studio" ? Object.values(state.all).map(item => item.proposal) : [] };
      if (target.startsWith("proposals?id=")) await state.onReview?.();
      if (target.startsWith("proposals?id=")) return state.all[new URLSearchParams(target.split("?")[1]).get("id")] ?? Promise.reject(new Error("Not there"));
      if (target === "manage-runs") return state.blockers ?? Promise.reject(new Error("No answer"));
      writes.push([org, target, body]);
      return { ok: true };
    },
  };
  // Port 0 would mean the default, so take a free one first.
  const probe = https.createServer().listen(0, "127.0.0.1");
  await new Promise(resolve => probe.once("listening", resolve));
  const { port } = probe.address();
  await new Promise(resolve => probe.close(resolve));
  const create = () => phoneAccess({ file, pages, backend, port, addresses: () => network.addresses, now: () => clock.now });
  const access = create();
  t.after(async () => { await access.stop(); fs.rmSync(folder, { recursive: true, force: true }); });
  const origin = `https://127.0.0.1:${port}`;
  const ask = (target, { body, cookie, method = body === undefined ? "GET" : "POST", headers = {} } = {}) => new Promise((resolve, reject) => {
    const req = https.request(origin, {
      path: target,
      method, rejectUnauthorized: false, agent: false,
      headers: {
        "User-Agent": iPhone, ...(cookie && { Cookie: cookie }),
        ...(method === "POST" && { Origin: origin, "Content-Type": "application/json" }), ...headers,
      },
    }, res => {
      const chunks = [];
      res.on("data", chunk => chunks.push(chunk));
      res.on("end", () => {
        const text = Buffer.concat(chunks).toString();
        resolve({ status: res.statusCode, headers: res.headers, text, data: text.startsWith("{") ? JSON.parse(text) : undefined });
      });
    });
    req.on("error", reject);
    req.end(typeof body === "object" ? JSON.stringify(body) : body);
  });
  const connect = async () => {
    await access.change({ action: "enable" });
    const { pairing } = await access.change({ action: "pair" });
    const reply = await ask("/api/pair", { body: { code: pairing.code } });
    assert.equal(reply.status, 200);
    return reply.headers["set-cookie"][0].split(";")[0];
  };
  return { access, ask, clock, connect, create, file, network, port, state, writes, origin };
}
const target = "/api/proposals/rts-studio/one";

test("the certificate is valid for this computer only", () => {
  const { key, cert, expires } = selfSignedCertificate(["192.168.1.20", "10.0.0.5"]);
  const parsed = new crypto.X509Certificate(cert);
  assert.equal(parsed.verify(parsed.publicKey), true);
  assert.equal(parsed.checkPrivateKey(crypto.createPrivateKey(key)), true);
  assert.equal(parsed.ca, false);
  assert.equal(parsed.checkIP("192.168.1.20"), "192.168.1.20");
  assert.equal(parsed.checkIP("192.168.1.21"), undefined);
  assert.deepEqual(parsed.keyUsage, ["1.3.6.1.5.5.7.3.1"]);
  assert.ok(Math.abs(Date.parse(parsed.validTo) - expires) < 1000);
  assert.ok(expires - Date.now() < 398 * 86_400_000);
});

test("only home network addresses count", () => {
  for (const address of ["192.168.1.5", "10.1.2.3", "172.20.0.1", "127.0.0.1", "::ffff:192.168.1.5"]) assert.equal(isHomeNetwork(address), true, address);
  for (const address of ["8.8.8.8", "172.32.0.1", "100.64.0.1", "2001:db8::1", "::ffff:8.8.8.8", "", undefined]) assert.equal(isHomeNetwork(address), false, address);
  const entry = (address, extra = {}) => ({ address, family: "IPv4", internal: false, ...extra });
  assert.deepEqual(homeAddresses({
    "vEthernet (WSL)": [entry("172.20.0.1")], Loopback: [entry("127.0.0.1", { internal: true })],
    "Wi-Fi": [entry("fe80::1", { family: "IPv6" }), entry("192.168.1.199")], VPN: [entry("100.64.0.9")], Unplugged: [entry("169.254.3.3")],
  }), ["192.168.1.199", "172.20.0.1"]);
});

test("nothing listens until the owner turns it on, and it stops when turned off", async t => {
  const { access, ask, create, file } = await setup(t);
  await access.start();
  await assert.rejects(ask("/"), { code: "ECONNREFUSED" });
  assert.equal((await access.change({ action: "pair" })).ok, false);
  assert.match((await access.change({ action: "enable" })).url, /^https:\/\/127\.0\.0\.1:\d+$/);
  assert.equal((await ask("/")).status, 200);
  if (process.platform !== "win32") assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  // A second dashboard reports the port instead of failing.
  const second = create();
  await second.start();
  assert.match(second.status().error, /is used by another program/);
  await access.change({ action: "disable" });
  await assert.rejects(ask("/"), { code: "ECONNREFUSED" });
  // The choice and the certificate outlive a restart.
  await access.change({ action: "enable" });
  await access.stop();
  const again = create();
  t.after(() => again.stop());
  await again.start();
  assert.equal((await ask("/")).status, 200);
});

test("the page is open on the chosen address only", async t => {
  const { access, ask, create, network, port } = await setup(t);
  const reach = host => new Promise((resolve, reject) => {
    https.get({ host, port, rejectUnauthorized: false, agent: false }, res => { res.resume(); resolve(res.statusCode); }).on("error", reject);
  });
  network.addresses = ["127.0.0.1", "127.0.0.2"];
  assert.deepEqual((await access.change({ action: "enable" })).others, ["127.0.0.2"]);
  assert.equal((await ask("/")).status, 200);
  await assert.rejects(reach("127.0.0.2"), { code: "ECONNREFUSED" });
  // On another network it closes, also after a restart, and comes back with the address.
  network.addresses = ["127.0.0.2"];
  await access.check();
  assert.deepEqual([access.status().url, access.status().address], [undefined, "127.0.0.1"]);
  for (const host of ["127.0.0.1", "127.0.0.2"]) await assert.rejects(reach(host), { code: "ECONNREFUSED" });
  const restarted = create();
  await restarted.start();
  assert.equal(restarted.status().url, undefined);
  await restarted.stop();
  // Turning it on again doesn't move it to this network.
  assert.deepEqual([(await access.change({ action: "enable" })).url, access.status().address], [undefined, "127.0.0.1"]);
  network.addresses = ["127.0.0.1", "127.0.0.2"];
  await access.check();
  assert.equal((await ask("/")).status, 200);
  // The owner can move it, but only to an address this computer has.
  assert.equal((await access.change({ action: "enable", address: "0.0.0.0" })).ok, false);
  assert.equal((await access.change({ action: "enable", address: "127.0.0.2" })).address, "127.0.0.2");
  assert.equal(await reach("127.0.0.2"), 200);
  await assert.rejects(ask("/"), { code: "ECONNREFUSED" });
  // It closes when the addresses can't be read, and when the choice can't be saved.
  const { addresses } = network;
  Object.defineProperty(network, "addresses", { configurable: true, get() { throw new Error("No answer"); } });
  await access.check();
  await assert.rejects(reach("127.0.0.2"), { code: "ECONNREFUSED" });
  Object.defineProperty(network, "addresses", { value: addresses });
  await access.check();
  assert.equal(await reach("127.0.0.2"), 200);
  t.mock.method(fs, "renameSync", () => { throw new Error("EPERM"); });
  assert.equal((await access.change({ action: "disable" })).unsaved, true);
  await access.check();
  await assert.rejects(reach("127.0.0.2"), { code: "ECONNREFUSED" });
});

test("only the phone page's own files are served without signing in", async t => {
  const { access, ask } = await setup(t);
  await access.change({ action: "enable" });
  for (const name of ["/", "/phone.js", "/phone.css"]) {
    const reply = await ask(name);
    assert.equal(reply.status, 200);
    assert.match(reply.headers["content-security-policy"], /default-src 'none'; script-src 'self'/);
    assert.equal(reply.headers["cache-control"], "no-store");
  }
  for (const name of ["/index.html", "/../phoneAccess.ts", "/%2e%2e/phoneAccess.ts", "/@fs/etc/passwd", "/api/orgs", "/api/orgs/default/author/proposals",
    "/api/proposals", target, "/data/orgs/default/catalog.json", "//"]) assert.equal((await ask(name)).status, 401, name);
  for (const action of ["approve", "reject"]) {
    assert.equal((await ask(`${target}/${action}`, { body: { revision: REVISION } })).status, 401);
  }
  assert.equal((await ask("/", { cookie: "__Host-rr-phone=" + "x".repeat(43) })).status, 200);
  assert.equal((await ask("/api/proposals", { cookie: "__Host-rr-phone=" + "x".repeat(43) })).status, 401);
});

test("a code works once, for five minutes and five tries", async t => {
  const { access, ask, clock, file } = await setup(t);
  await access.change({ action: "enable" });
  const pair = code => ask("/api/pair", { body: { code } });
  assert.equal((await pair("")).status, 403);
  let { pairing } = await access.change({ action: "pair" });
  assert.match(pairing.code, /^\d{8}$/);
  const wrong = pairing.code === "00000000" ? "11111111" : "00000000";
  for (let count = 0; count < 5; count += 1) assert.equal((await pair(wrong)).status, 403);
  assert.equal((await pair(pairing.code)).status, 403, "the right code no longer works after five wrong ones");
  ({ pairing } = await access.change({ action: "pair" }));
  clock.now += 5 * 60_000;
  assert.equal((await pair(pairing.code)).status, 403, "expired");
  ({ pairing } = await access.change({ action: "pair" }));
  const reply = await pair(pairing.code.replace(/(....)/, "$1 "));
  assert.equal(reply.status, 200);
  const [cookie] = reply.headers["set-cookie"];
  assert.match(cookie, /^__Host-rr-phone=[\w-]{43}; Path=\/; Max-Age=2592000; Secure; HttpOnly; SameSite=Strict$/);
  assert.equal(fs.readFileSync(file, "utf8").includes(cookie.slice(16, 59)), false, "only a hash is saved");
  assert.equal((await pair(pairing.code)).status, 403, "used");
  const { phones } = access.status();
  assert.deepEqual(phones.map(phone => phone.name), ["iPhone"]);
  assert.equal(JSON.stringify(access.status()).includes("hash"), false);
});

test("signing in ends when it is disconnected, signed out or 30 days old", async t => {
  const { access, ask, clock, connect } = await setup(t);
  const status = async cookie => (await ask("/api/proposals", { cookie })).status;
  const [first, second, third] = [await connect(), await connect(), await connect()];
  assert.deepEqual([await status(first), await status(second)], [200, 200]);
  await access.change({ action: "disconnect", id: access.status().phones[0].id });
  assert.deepEqual([await status(first), await status(second)], [401, 200]);
  assert.equal((await ask("/api/sign-out", { cookie: second, body: {} })).status, 200);
  assert.deepEqual([await status(second), await status(third)], [401, 200]);
  clock.now += 30 * 86_400_000;
  assert.equal(await status(third), 401);
});

test("requests from other sites, names and formats are refused", async t => {
  const { ask, connect, origin, writes } = await setup(t);
  const cookie = await connect();
  const send = (headers, body = { revision: REVISION }) => ask(`${target}/approve`, { cookie, body, headers });
  for (const headers of [{ Origin: "https://evil.example" }, { Origin: origin.replace("https", "http") }, { Origin: "null" },
    { "Sec-Fetch-Site": "cross-site" }, { "Sec-Fetch-Site": "same-site" }, { Host: "evil.example" }, { Host: "localhost" }]) {
    assert.equal((await send(headers)).status, 403, JSON.stringify(headers));
  }
  assert.equal((await send({ "Content-Type": "text/plain" })).status, 415);
  assert.equal((await send({}, "[]")).status, 400);
  assert.equal((await send({}, JSON.stringify({ revision: "x".repeat(5000) }))).status, 413);
  assert.equal((await ask(`${target}/approve`, { cookie })).status, 404);
  for (const wrong of ["/api/proposals/unknown/one", "/api/proposals/rts-studio/one%26preview=1", "/api/proposals/rts-studio/one/promote", "/api/proposals/../default"]) {
    assert.equal((await ask(wrong, { cookie })).status, 404, wrong);
  }
  assert.deepEqual(writes, []);
});

test("another host name or a public address gets nothing, not even the sign-in page", async t => {
  const { ask, connect } = await setup(t);
  const cookie = await connect();
  for (const Host of ["evil.example", "localhost", "[::1]"]) {
    for (const path of ["/", "/api/proposals"]) assert.equal((await ask(path, { cookie, headers: { Host } })).status, 403, Host + path);
  }
  // Every caller now counts as being outside the home network.
  t.mock.method(net.BlockList.prototype, "check", () => false);
  for (const path of ["/", "/api/proposals"]) assert.equal((await ask(path, { cookie })).status, 403, path);
});

test("one device can't take every connection", async t => {
  const { access, ask, port } = await setup(t);
  await access.change({ action: "enable" });
  const idle = Array.from({ length: 17 }, () => net.connect(port, "127.0.0.1").on("error", () => {}));
  t.after(() => idle.forEach(socket => socket.destroy()));
  // The one too many is closed at once.
  await Promise.race(idle.map(socket => new Promise(resolve => socket.once("close", resolve))));
  await assert.rejects(ask("/"));
  await Promise.all(idle.map(socket => new Promise(resolve => socket.destroyed ? resolve() : socket.once("close", resolve).destroy())));
  await new Promise(resolve => setTimeout(resolve, 50));
  assert.equal((await ask("/")).status, 200);
});

test("a disconnect that can't be saved holds, and is saved later", async t => {
  const { access, ask, connect, create } = await setup(t);
  const cookie = await connect();
  const rename = t.mock.method(fs, "renameSync", () => { throw new Error("EPERM"); });
  assert.equal((await access.change({ action: "disconnect", id: access.status().phones[0].id })).unsaved, true);
  await access.check();
  assert.equal((await ask("/api/proposals", { cookie })).status, 401);
  rename.mock.restore();
  await access.check();
  assert.equal(access.status().unsaved, false);
  await access.stop();
  const restarted = create();
  t.after(() => restarted.stop());
  await restarted.start();
  assert.equal((await ask("/api/proposals", { cookie })).status, 401);
});

test("a second dashboard of the same checkout respects what the first one took away", async t => {
  const { access, ask, connect, create } = await setup(t);
  const cookie = await connect();
  const second = create();
  t.after(() => second.stop());
  await second.start();
  // The second one can disconnect a phone that uses the first one's page.
  await second.change({ action: "disconnect", id: second.status().phones[0].id });
  assert.equal((await ask("/api/proposals", { cookie })).status, 401);
  await access.change({ action: "disable" });
  await second.check();
  assert.deepEqual([second.status().enabled, second.status().url], [false, undefined]);
  await assert.rejects(ask("/"), { code: "ECONNREFUSED" });
  // Turning it on again there doesn't bring the phone back.
  await second.change({ action: "enable" });
  assert.equal((await ask("/api/proposals", { cookie })).status, 401);
});

test("nobody gets in while the settings can't be read", async t => {
  const { access, ask, connect, file } = await setup(t);
  const cookie = await connect();
  const read = fs.readFileSync;
  const mock = t.mock.method(fs, "readFileSync", (name, ...rest) => {
    if (name === file) throw Object.assign(new Error("Busy"), { code: "EBUSY" });
    return read(name, ...rest);
  });
  assert.equal((await ask("/api/proposals", { cookie })).status, 503);
  await access.check();
  await assert.rejects(ask("/"), { code: "ECONNREFUSED" });
  // Nothing is lost.
  mock.mock.restore();
  await access.check();
  const reply = await ask("/api/proposals", { cookie });
  assert.deepEqual([reply.status, reply.headers["cache-control"]], [200, "no-store"]);
});

test("proposals from every organization are listed, and one failure hides nothing else", async t => {
  const { ask, connect } = await setup(t, { broken: ["default"] });
  const { data } = await ask("/api/proposals", { cookie: await connect() });
  assert.match(data.organizations[0].error, /Could not load/);
  assert.equal(data.organizations[1].name, "RTS Studio");
  assert.deepEqual(data.organizations[1].proposals.map(item => item.summary), ["About one"]);
});

test("approving publishes exactly what was read", async t => {
  const scope = { organization_id: "rts-studio" };
  const id = letter => letter.repeat(32);
  const { ask, connect, state, writes } = await setup(t, { details: {
    ["feedback-" + id("b")]: reviewed(proposal("feedback-" + id("b"), { feedback_scope: scope }), { feedback_review_revision: REVISION }),
    ["manager-" + id("c")]: reviewed(proposal("manager-" + id("c"), { manager_scope: scope }), { manager_review_revision: REVISION }),
    ["policy-revision-1"]: reviewed(proposal("policy-revision-1"), { policy_review_revision: REVISION }),
  } });
  const cookie = await connect();
  assert.equal((await ask(target, { cookie })).data.revision, REVISION);
  const approve = (name, revision = REVISION) => ask(`/api/proposals/rts-studio/${name}/approve`, { cookie, body: { revision } });
  for (const name of Object.keys(state.all)) assert.equal((await approve(name)).status, 200, name);
  assert.deepEqual(writes, [
    ["rts-studio", "promote", { id: "one", author: "studio-phone", reviewed_revision: REVISION }],
    ["rts-studio", "approve-feedback", { id: "feedback-" + id("b"), revision: REVISION }],
    ["rts-studio", "approve-manager", { id: "manager-" + id("c"), revision: REVISION }],
    ["rts-studio", "promote", { id: "policy-revision-1", author: "studio-phone", reviewed_policy_revision: REVISION }],
  ]);
  writes.length = 0;
  assert.equal((await approve("one", "b".repeat(64))).status, 409);
  assert.equal((await approve("one", null)).status, 400);
  assert.deepEqual(writes, []);
});

test("the phone lists proposals by number", async t => {
  const order = position => ({ position, total: 2, changed: false, missing: [], waiting_on: [] });
  const { ask, connect } = await setup(t, { details: {
    one: reviewed({ ...proposal("one"), order: order(2) }, { order: order(2), review_revision: REVISION }),
    two: reviewed({ ...proposal("two"), order: order(1) }, { order: order(1), review_revision: REVISION }),
  } });
  const cookie = await connect();
  const [, studio] = (await ask("/api/proposals", { cookie })).data.organizations;
  assert.deepEqual(studio.proposals.map(item => [item.id, item.position]), [["two", 1], ["one", 2]]);
  const { position, total } = (await ask(target, { cookie })).data;
  assert.deepEqual([position, total], [2, 2]);
});

test("proposals that need the PC can't be approved, even by a direct request", async t => {
  const { ask, connect, state, writes } = await setup(t);
  const cookie = await connect();
  const refused = async reason => {
    const reply = await ask(`${target}/approve`, { cookie, body: { revision: REVISION } });
    assert.equal(reply.status, 409);
    assert.match(reply.data.error, reason);
    assert.match((await ask(target, { cookie })).data.hold, reason);
  };
  const ready = state.all.one;
  state.all.one = { ...ready, security_weakening_detected: true };
  await refused(/removes a safeguard/);
  state.all.one = { ...ready, hidden_text: true };
  await refused(/looks like a secret and is hidden/);
  state.all.one = { ...ready, policy_review_error: "The live definition changed." };
  await refused(/live definition changed/);
  state.all.one = { ...ready, review_revision: undefined };
  await refused(/review is incomplete/);
  state.all.one = { ...ready, proposal: { ...ready.proposal, status: "promoted" } };
  await refused(/already promoted/);
  state.all.one = { ...ready, live_changed: true };
  await refused(/changed after this was staged/);
  const order = { position: 2, total: 2, changed: false, missing: [], waiting_on: [{ id: "two", kind: "role", target_id: "role-two", any_of: ["two"] }] };
  state.all.one = { ...ready, order };
  await refused(/Approve the role “[^”]+” first/);
  state.all.one = { ...ready, order: { ...order, waiting_on: [], missing: [{ kind: "policy", target_id: "policy-gone" }] } };
  await refused(/not live and not proposed/);
  state.all.one = ready;
  state.blockers = { runs: [{}], sessions: [] };
  await refused(/still uses it/);
  state.blockers = null;
  await refused(/Could not check/);
  assert.deepEqual(writes, []);
});

test("rejecting discards the version that was read", async t => {
  const { ask, connect, writes } = await setup(t);
  const cookie = await connect();
  const reject = updated => ask(`${target}/reject`, { cookie, body: { updated } });
  assert.equal((await reject("2026-01-03T00:00:00Z")).status, 409);
  assert.deepEqual(writes, []);
  assert.equal((await reject("2026-01-02T00:00:00Z")).status, 200);
  assert.deepEqual(writes, [["rts-studio", "discard", { id: "one", reason: "Rejected from a phone", author: "studio-phone", reviewed_updated_at: "2026-01-02T00:00:00Z" }]]);
});

test("disconnecting a phone or turning the page off stops a decision that is still being checked", async t => {
  const { access, ask, connect, state, writes } = await setup(t);
  for (const change of [() => ({ action: "disconnect", id: access.status().phones[0].id }), () => ({ action: "disable" })]) {
    for (const [action, body] of [["approve", { revision: REVISION }], ["reject", { updated: "2026-01-02T00:00:00Z" }]]) {
      const cookie = await connect();
      state.onReview = async () => { state.onReview = undefined; await access.change(change()); };
      const reply = await ask(`${target}/${action}`, { cookie, body }).catch(error => error);
      assert.ok(reply.status === 401 || reply.code === "ECONNRESET", action);
      assert.equal(state.onReview, undefined);
      await access.change({ action: "disable" });
      for (const phone of access.status().phones) await access.change({ action: "disconnect", id: phone.id });
    }
  }
  assert.deepEqual(writes, []);
  const cookie = await connect();
  state.onReview = async () => { state.onReview = undefined; await access.change({ action: "disconnect", id: access.status().phones[0].id }); };
  await assert.rejects(ask(target, { cookie }), { code: "ECONNRESET" }, "a proposal being read is not sent either");
});

test("the phone is told what else approving does", async t => {
  const manager_scope = { organization_id: "rts-studio", team_id: "payments", session_id: "s", assign_workflow: true };
  const { ask, connect, state } = await setup(t);
  const cookie = await connect();
  const read = async () => (await ask(target, { cookie })).data;
  assert.deepEqual([(await read()).team, (await read()).activates], [null, false]);
  state.all.one = reviewed(proposal("one", { kind: "workflow", manager_scope }), { manager_review_revision: REVISION, activates_role: true });
  assert.deepEqual([(await read()).team, (await read()).activates], ["payments", true]);
});

test("a connected phone can browse every organization, and nobody else can", async t => {
  const { access, ask, connect, state } = await setup(t);
  await access.change({ action: "enable" });
  const files = ["/assets/app-1.js", "/data/orgs/rts-studio/catalog.json", "/api/orgs"];
  const open = await ask("/o/rts-studio/workflow");
  assert.deepEqual([open.status, open.headers.location, open.text], [303, "/", ""]);
  for (const file of files) assert.equal((await ask(file)).status, 401, file);
  const cookie = await connect();
  const page = await ask("/o/rts-studio/workflow?view=runs", { cookie });
  assert.equal(page.status, 200);
  assert.match(page.text, /rr-phone-view/);
  assert.match(page.headers["content-security-policy"], /script-src 'self'; .*frame-ancestors 'none'/);
  assert.deepEqual(await Promise.all(files.map(async file => (await ask(file, { cookie })).text)),
    ["app()", '{"private":true}', JSON.stringify([{ id: "default", name: "Default" }, { id: "rts-studio", name: "RTS Studio" }])]);
  assert.deepEqual(state.asked, ["/data/orgs/rts-studio/catalog.json"]);
  for (const file of files) assert.equal((await ask(file, { cookie, headers: { "Sec-Fetch-Site": "cross-site" } })).status, 403, file);
  for (const wrong of ["/index.html", "/assets/", "/assets/../index.html", "/assets/%2e%2e/index.html", "/data/orgs/unknown/catalog.json", "/data/catalog.json",
    "/data/orgs/rts-studio/../default/catalog.json", "/data/orgs/rts-studio/a/b.json", "/@fs/etc/passwd", "/src/main.tsx", "//evil.example/x",
    "/api/orgs/rts-studio/projects", "/api/orgs/rts-studio/author/proposals"]) assert.equal((await ask(wrong, { cookie })).status, 404, wrong);
  assert.equal((await ask("/data/orgs/rts-studio/catalog.json", { cookie, body: {} })).status, 404);
  assert.equal(state.asked.length, 1);
  for (const name of ["/data/orgs/rts-studio/catalog.json", "/o/rts-studio/overview"]) {
    const { status, headers } = await ask(name, { cookie });
    assert.deepEqual([status, headers["cache-control"]], [200, "no-store"], name);
  }
  await access.change({ action: "disconnect", id: access.status().phones[0].id });
  assert.equal((await ask("/data/orgs/rts-studio/catalog.json", { cookie })).status, 401);
  const again = await connect();
  state.onData = async () => { await access.change({ action: "disconnect", id: access.status().phones[0].id }); };
  await assert.rejects(ask("/data/orgs/rts-studio/catalog.json", { cookie: again }), { code: "ECONNRESET" });
});

test("the built pages are made again after a failure and removed at the end", async t => {
  const { access, ask, connect, state } = await setup(t);
  state.failBuild = true;
  const cookie = await connect();
  const failed = await ask("/o/default/", { cookie });
  assert.equal(failed.status, 503);
  assert.equal(failed.text.includes("rr-phone-"), false);
  state.failBuild = false;
  assert.equal((await ask("/o/default/", { cookie })).status, 200);
  // A cleaned temporary folder is noticed and built again.
  fs.rmSync(state.built.at(-1), { recursive: true });
  assert.equal((await ask("/o/default/", { cookie })).status, 503);
  assert.equal((await ask("/o/default/", { cookie })).status, 200);
  const count = state.built.length;
  assert.equal((await ask("/o/default/", { cookie })).status, 200);
  assert.equal(state.built.length, count);
  await access.change({ action: "disable" });
  for (let tries = 0; tries < 50 && state.built.some(folder => fs.existsSync(folder)); tries += 1) await new Promise(resolve => setTimeout(resolve, 20));
  assert.deepEqual(state.built.filter(folder => fs.existsSync(folder)), []);
});

test("phone access can be turned off when no temporary folder can be made", async t => {
  const { access, ask } = await setup(t);
  t.mock.method(fs, "mkdtempSync", () => { throw new Error("Disk full"); });
  const { error, url } = await access.change({ action: "enable" });
  assert.deepEqual([error, Boolean(url)], [undefined, true]);
  assert.equal((await ask("/")).status, 200);
  await access.change({ action: "disable" });
  await assert.rejects(ask("/"), { code: "ECONNREFUSED" });
});

test("damaged settings let no phone in", async t => {
  const { access, connect, create, file } = await setup(t);
  await connect();
  await access.stop();
  for (const text of ["", "{}", "null", '{"enabled":true,"phones":[{}]}']) {
    fs.writeFileSync(file, text);
    const next = create();
    await next.start();
    assert.deepEqual([next.status().enabled, next.status().url], [false, undefined]);
  }
});

test("a dashboard that is open to the network never starts phone approvals", async t => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "rr-phone-"));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  const file = path.join(folder, ".reality-rode", "phone-access", draftScope(folder).split(" ")[0] + ".json");
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify({ enabled: true, phones: [] }));
  const plugin = authoringPlugin(folder, folder);
  plugin.configResolved({ server: { host: "0.0.0.0" } });
  const httpServer = new EventEmitter();
  let handler;
  plugin.configureServer({ httpServer, middlewares: { use: value => { handler = value; } } });
  assert.equal(httpServer.listenerCount("listening"), 0);
  const res = { setHeader() {}, end(body) { this.body = body; } };
  await handler({ url: "/api/orgs/default/author/phone-access", headers: {}, socket: {} }, res, assert.fail);
  assert.equal(res.statusCode, 403);
  httpServer.emit("close");
});
