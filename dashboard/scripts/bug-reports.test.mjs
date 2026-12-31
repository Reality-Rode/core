import assert from "node:assert/strict";
import childProcess from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough } from "node:stream";
import test from "node:test";
import bugReportPlugin from "../server/bugReportPlugin.ts";
import { bugReportDrafts } from "../server/bugReportDrafts.ts";

const ISSUE = "The completed handoff still shows Waiting in the receiving role";
const REPORT = { area: "Workflow or handoff", impact: "Unsure", issue: ISSUE };
const observation = (changes = {}) => ({ task: "run-1", ...REPORT, ...changes });
const fields = (changes = {}) => ({ ...REPORT, steps: "", environment: "", email: "", ...changes });

function studio({ enabled = true, host = "127.0.0.1" } = {}) {
  const plugin = bugReportPlugin(enabled);
  plugin.configResolved({ server: { host } });
  const token = plugin.transformIndexHtml("")?.tags?.[0].attrs.content;
  let handle;
  plugin.configureServer({ middlewares: { use(handler) { handle = handler; } } });
  async function call(action, body, { method = body === undefined ? "GET" : "POST", org = "default", bearer = token, remoteAddress = "127.0.0.1", headers = {} } = {}) {
    const req = Object.assign(new PassThrough(), {
      method, url: `/api/orgs/${org}/bug-reports${action && "/" + action}`, socket: { remoteAddress },
      headers: { host: "127.0.0.1:5173", "content-type": "application/json", ...(bearer && { authorization: "Bearer " + bearer }), ...headers },
    });
    let text = "", passed = false;
    const res = { setHeader() {}, end(value) { text = value; } };
    const reply = handle(req, res, () => { passed = true; });
    req.end(typeof body === "string" ? body : JSON.stringify(body));
    await reply;
    return passed ? { passed } : { status: res.statusCode, ...JSON.parse(text) };
  }
  return { token, call, observe: (value, options) => call("observations", value, { bearer: "", ...options }), list: async () => (await call("")).drafts };
}

test("drafts are off by default and on a dashboard shared with the network", async t => {
  const saved = process.env.RR_BUG_REPORT_DRAFTS;
  delete process.env.RR_BUG_REPORT_DRAFTS;
  t.after(() => { if (saved !== undefined) process.env.RR_BUG_REPORT_DRAFTS = saved; });
  assert.equal(bugReportPlugin().transformIndexHtml("html"), "html");
  for (const options of [{ enabled: false }, { host: "0.0.0.0" }, { host: true }]) {
    const { token, call, observe } = studio(options);
    assert.equal(token, undefined);
    assert.deepEqual(await observe(observation()), { passed: true });
    assert.deepEqual(await call(""), { passed: true });
  }
});

test("agents can only add observations, and only the review page can read, edit or dismiss", async () => {
  const { call, observe, list } = studio();
  assert.deepEqual(await observe(observation()), { status: 200, ok: true });
  const [{ id }] = await list();
  for (const bearer of ["", "wrong"]) {
    assert.equal((await call("", undefined, { bearer })).status, 401);
    assert.equal((await call("edit", { id, revision: 1, fields: fields() }, { bearer })).status, 401);
    assert.equal((await call("dismiss", { id }, { bearer })).status, 401);
  }
  assert.equal((await observe(observation(), { headers: { origin: "http://127.0.0.1:5173" } })).status, 403);
  assert.equal((await observe(observation(), { headers: { "sec-fetch-site": "none" } })).status, 403);
  assert.equal((await observe(observation(), { headers: { host: "other.invalid" } })).status, 403);
  assert.equal((await observe(observation(), { remoteAddress: "192.0.2.1" })).status, 403);
  assert.equal((await call("dismiss", { id }, { headers: { origin: "https://other.invalid" } })).status, 403);
  assert.equal((await observe(observation(), { headers: { "content-type": "text/plain" } })).status, 415);
  assert.equal((await observe("{")).status, 400);
  assert.equal((await observe("x".repeat(17_000))).status, 413);
  assert.equal((await call("dismiss", { id }, { org: "other" })).status, 404);
  assert.deepEqual((await call("", undefined, { org: "other" })).drafts, []);
  assert.equal((await list())[0].observations, 1);
});

test("there is no route that sends or approves", async () => {
  const { call, observe } = studio();
  await observe(observation());
  for (const action of ["send", "approve", "submit", "deliver"]) assert.deepEqual(await call(action, {}), { passed: true });
});

test("the whole flow runs with connections, processes and file writes blocked", async t => {
  const attempts = [];
  const block = (target, name) => t.mock.method(target, name, () => { attempts.push(name); throw new Error("blocked"); });
  block(globalThis, "fetch");
  block(net.Socket.prototype, "connect");
  block(http, "request");
  for (const name of ["spawn", "execFile", "execFileSync"]) block(childProcess, name);
  for (const name of ["writeFile", "writeFileSync", "appendFile", "appendFileSync", "createWriteStream"]) block(fs, name);
  syncBuiltinESMExports();
  t.after(() => { t.mock.restoreAll(); syncBuiltinESMExports(); });
  const { call, observe, list } = studio();
  await observe(observation());
  await observe(observation({ issue: "Refresh button missing entirely", area: "Dashboard" }));
  const [first, second] = await list();
  assert.equal((await call("edit", { id: first.id, revision: 1, fields: fields({ impact: "Blocked" }) })).status, 200);
  for (const { id } of [first, second]) assert.equal((await call("dismiss", { id })).status, 200);
  assert.deepEqual(await list(), []);
  assert.deepEqual(attempts, []);
});

test("two agents that notice the same problem produce one draft", async () => {
  const { observe, list } = studio();
  await observe(observation());
  await observe(observation({ issue: "A handoff that finished still displays Waiting for the receiving role", environment: "1.2 Windows" }));
  assert.equal((await list()).length, 1);
  assert.equal((await list())[0].observations, 2);
  assert.equal((await list())[0].fields.issue, ISSUE);
  await observe(observation({ issue: "Assigned paths vanish when the editor reloads" }));
  await observe(observation({ area: "Dashboard" }));
  await observe(observation({ task: "run-2" }));
  assert.equal((await list()).length, 4);
});

test("a different build is a different problem, and text without Latin words is not merged", () => {
  const drafts = bugReportDrafts();
  drafts.observe("default", observation({ environment: "1.2" }));
  drafts.observe("default", observation({ environment: "1.3" }));
  drafts.observe("default", observation({ issue: "停止" }));
  drafts.observe("default", observation({ issue: "再開" }));
  assert.equal(drafts.list("default").length, 4);
});

test("dismissing discards the draft and stops repeated prompts, without telling the agent", async () => {
  const { call, observe, list } = studio();
  const first = await observe(observation());
  await call("dismiss", { id: (await list())[0].id });
  assert.deepEqual(await observe(observation()), first);
  assert.deepEqual(await list(), []);
  await observe(observation({ task: "run-2" }));
  assert.equal((await list()).length, 1);
});

test("an unanswered draft is discarded after a day and does not come back", () => {
  let now = 0;
  const drafts = bugReportDrafts(() => now);
  drafts.observe("default", observation());
  const [{ id }] = drafts.list("default");
  now = 24 * 60 * 60 * 1000 - 1;
  assert.equal(drafts.list("default").length, 1);
  now += 1;
  assert.throws(() => drafts.edit("default", { id, revision: 1, fields: fields() }), { status: 404 });
  drafts.observe("default", observation());
  assert.deepEqual(drafts.list("default"), []);
});

test("an edit keeps only the reviewed fields and refuses an outdated copy", async () => {
  const { call, observe, list } = studio();
  await observe(observation());
  const [{ id }] = await list();
  const edited = fields({ issue: "Handoff shows Waiting", email: "sam@example.org" });
  const saved = await call("edit", { id, revision: 1, fields: edited });
  assert.equal(saved.draft.revision, 2);
  assert.deepEqual(saved.draft.fields, edited);
  assert.equal((await call("edit", { id, revision: 1, fields: fields() })).status, 409);
  assert.equal((await call("edit", { id, revision: 2, fields: { ...fields(), project: "x" } })).status, 400);
  assert.equal((await call("edit", { id, revision: 2, fields: fields({ issue: " " }) })).status, 400);
  assert.deepEqual((await list())[0].fields, edited);
  // Repeats still match what the agent first noticed.
  await observe(observation());
  assert.equal((await list()).length, 1);
});

test("private details are refused from agents and again after an edit", async () => {
  const { call, observe, list } = studio();
  const samples = [
    "Saved in C:\\Users\\sam\\game", "Opened /home/sam/game", "See ~/notes/plan", "Edited src/player/jump.ts", "\\\\server\\share",
    "See https://example.org/x", "Ask sam@example.org", "password=hunter22", '"api_key": "abcd1234"', "Bearer abcdefgh12345",
    "ghp_" + "a1".repeat(12), "id 3f2b8c1e-9d4a-4c55-8f10-0a1b2c3d4e5f", "-----BEGIN PRIVATE KEY-----",
    "Traceback (most recent call last)", "x\n    at run:10:5",
  ];
  for (const text of samples) {
    const reply = await observe(observation({ steps: text }));
    assert.equal(reply.status, 422, text);
    assert.ok(reply.findings.every(item => item.field === "steps"), text);
    assert.equal(new Set(reply.findings.map(item => item.reason)).size, reply.findings.length, text);
  }
  assert.deepEqual(await list(), []);
  for (const text of ["Open the and/or filter on Windows/Linux", "Version 1.2.3, 24/7", "The token count is wrong: 12 of 30", "Step 1: refresh"]) {
    assert.equal((await observe(observation({ steps: text, task: "t" + text.length }))).status, 200, text);
  }
  const [{ id }] = await list();
  assert.equal((await call("edit", { id, revision: 1, fields: fields({ issue: samples[0] }) })).status, 422);
  assert.equal((await list())[0].fields.issue, ISSUE);
});

test("agents cannot attach files, supply an email or add fields", async () => {
  const { observe, list } = studio();
  for (const change of [{ email: "a@b.co" }, { attachment: "log" }, { approved: true }, { source: "customer" }, { task: "" }, { task: 3 },
    { area: "Other" }, { impact: "" }, { issue: "" }, { issue: ["x"] }, { issue: "x".repeat(2001) }, { issue: "a\u0000b" }, { issue: "a\ud800b" }]) {
    assert.equal((await observe(observation(change))).status, 400, JSON.stringify(change));
  }
  assert.equal((await observe([observation()])).status, 400);
  assert.deepEqual(await list(), []);
});

test("a flood of observations cannot fill the review", async () => {
  const { observe, list } = studio();
  const statuses = [];
  for (let n = 0; n < 7; n += 1) statuses.push((await observe(observation({ task: "run-" + n }))).status);
  assert.deepEqual(statuses, [200, 200, 200, 200, 200, 429, 429]);
  assert.equal((await list()).length, 5);
});
