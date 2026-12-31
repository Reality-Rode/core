import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough } from "node:stream";
import test from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";
import {
  cancelDirectSession,
  cancelManagedRun,
  listProposalBlockers,
  listRunControls,
  listSessionControls,
} from "../src/lib/api.ts";
import { canPromoteProposal, runRecoveryPrompt, selectedRunControl, visibleRunControls } from "../src/lib/runControls.ts";
import { selectedSessionControl, visibleSessionControls } from "../src/lib/sessionControls.ts";

const id = "prop-example";
const manageRoute = (org) => `/api/orgs/${org}/author/manage-runs`;
const run = {
  run_id: "run-123", workflow_id: "shared-workflow", team_id: "team-one", status: "paused", version: 3,
  active_step_id: "review", health: "attention", reason: null, can_cancel: true, can_restart: false, revoked: false,
};
const listBlockers = { action: "list", proposal_id: id };
const cancelRun = { action: "cancel", run_id: run.run_id, expected_version: run.version };
const sessionRoute = org => `/api/orgs/${org}/author/manage-sessions`;
const direct = {
  session_id: "direct-session", reference: "session-example", revision: "1".repeat(64),
  workflow_id: "shared-workflow", role_id: "role-example", team_id: "team-one",
  updated_at: "2026-12-30T00:00:00Z", can_cancel: true,
};
const listSessions = { action: "list_sessions", team_id: direct.team_id };
const cancelSession = { action: "cancel_session", reference: direct.reference,
  expected_revision: direct.revision, team_id: direct.team_id, confirmed: true };

function localStudio(host = "127.0.0.1") {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host } });
  const token = plugin.transformIndexHtml("")?.tags?.find(item => item.attrs.name === "rr-author-token")?.attrs.content;
  let handle;
  plugin.configureServer({ middlewares: { use(handler) { handle = handler; } } });
  return async (url, { authenticated = true, remoteAddress = "127.0.0.1", headers = {}, method = "POST", body = listBlockers } = {}) => {
    const req = Object.assign(new PassThrough(), {
      method, url, socket: { remoteAddress },
      headers: {
        host: "127.0.0.1:5173",
        ...(authenticated && token && { authorization: "Bearer " + token }),
        ...headers,
      },
    });
    let payload;
    const res = { setHeader() {}, end(data) { payload = JSON.parse(data); } };
    const handling = handle(req, res, () => assert.fail("request bypassed the authoring boundary"));
    req.end(JSON.stringify(body));
    await handling;
    return { status: res.statusCode, payload };
  };
}

test("managed run controls require an authenticated organization-scoped local request", async () => {
  const invoke = localStudio();
  const options = { body: cancelRun };
  assert.equal((await invoke(manageRoute("default"), { ...options, authenticated: false })).status, 401);
  assert.equal((await invoke(manageRoute("default"), { ...options, remoteAddress: "192.0.2.1" })).status, 403);
  assert.equal((await invoke(manageRoute("default"), { ...options, headers: { origin: "https://other.invalid" } })).status, 403);
  assert.equal((await invoke(manageRoute("default"), { ...options, headers: { "x-forwarded-for": "192.0.2.1" } })).status, 403);
  assert.equal((await invoke("/api/author/manage-runs", options)).status, 404);
  assert.equal((await invoke(manageRoute("default"), { body: { action: "list", padding: "x".repeat(1024) } })).status, 413);
  assert.equal((await localStudio("0.0.0.0")(manageRoute("default"), options)).status, 403);
});

test("direct session controls require authenticated organization-scoped local JSON without Studio jobs", async () => {
  const invoke = localStudio();
  const options = { body: cancelSession, headers: { "content-type": "application/json" } };
  assert.equal((await invoke(sessionRoute("default"), { ...options, authenticated: false })).status, 401);
  assert.equal((await invoke(sessionRoute("default"), { ...options, remoteAddress: "192.0.2.1" })).status, 403);
  assert.equal((await invoke(sessionRoute("default"), { ...options, headers: { origin: "https://other.invalid" } })).status, 403);
  assert.equal((await invoke(sessionRoute("default"), { ...options, headers: { "x-forwarded-for": "192.0.2.1" } })).status, 403);
  assert.equal((await invoke("/api/author/manage-sessions", options)).status, 404);
  assert.equal((await invoke(sessionRoute("default"), { ...options, method: "GET" })).status, 404);
  assert.equal((await invoke(sessionRoute("default"), { ...options, headers: { ...options.headers, "x-studio-job": "1" } })).status, 404);
  assert.equal((await invoke(sessionRoute("default"), { ...options, headers: { "content-type": "text/plain" } })).status, 415);
  assert.equal((await invoke(sessionRoute("default"), { ...options, body: [] })).status, 400);
  assert.equal((await invoke(sessionRoute("default"), { ...options, body: { ...cancelSession, padding: "x".repeat(1024) } })).status, 413);
  assert.equal((await localStudio("0.0.0.0")(sessionRoute("default"), options)).status, 403);
});

test("run and session bridges use fixed Python entry points and isolate the operator grant", async t => {
  const calls = [];
  const previousGrant = process.env.RR_WORKFLOW_OPERATOR_TOKEN;
  process.env.RR_WORKFLOW_OPERATOR_TOKEN = "test-operator-grant";
  t.after(() => {
    if (previousGrant === undefined) delete process.env.RR_WORKFLOW_OPERATOR_TOKEN;
    else process.env.RR_WORKFLOW_OPERATOR_TOKEN = previousGrant;
  });
  t.mock.method(childProcess, "spawn", (_py, args, options) => {
    assert.equal(options.shell, false);
    const child = new EventEmitter();
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    child.stdin = new PassThrough();
    const chunks = [];
    child.stdin.on("data", chunk => chunks.push(chunk));
    child.stdin.on("end", () => {
      const list = ["-B", "-m", "pipeline.orgs", "list"];
      let result;
      if (args.join(" ") === list.join(" ")) {
        assert.equal(options.env.RR_WORKFLOW_OPERATOR_TOKEN, undefined);
        result = ["default", "other"].map(id => ({ id, valid: true }));
      } else {
        const body = JSON.parse(Buffer.concat(chunks).toString("utf-8"));
        const directSession = body.action === "list_sessions" || body.action === "cancel_session";
        const entry = directSession
          ? "from pipeline.session_management import studio_manage_sessions; raise SystemExit(studio_manage_sessions())"
          : "from pipeline.run_management import studio_manage_runs; raise SystemExit(studio_manage_runs())";
        assert.deepEqual(args.slice(0, -1), ["-B", "-c", entry]);
        assert.equal(options.env.RR_WORKFLOW_OPERATOR_TOKEN, directSession ? undefined : "test-operator-grant");
        const org = args.at(-1);
        calls.push({ org, body });
        result = org === "other" ? { ok: false, error: "The run is unavailable." }
          : body.action === "list" ? { ok: true, runs: [run] }
          : body.action === "list_sessions" ? { ok: true, sessions: [direct] } : { ok: true };
      }
      child.stdout.end(JSON.stringify(result));
      child.emit("close", result.ok === false ? 1 : 0);
    });
    return child;
  });
  syncBuiltinESMExports();
  t.after(() => {
    t.mock.restoreAll();
    syncBuiltinESMExports();
  });

  const invoke = localStudio();
  assert.equal((await invoke(manageRoute("missing"), { body: cancelRun })).status, 404);
  assert.equal((await invoke(manageRoute("default"), { method: "GET", body: listBlockers })).status, 404);
  assert.deepEqual(await invoke(manageRoute("default"), { body: listBlockers }), {
    status: 200, payload: { ok: true, runs: [run] },
  });
  assert.deepEqual(await invoke(manageRoute("other"), { body: cancelRun }), {
    status: 400, payload: { ok: false, error: "The run is unavailable." },
  });
  assert.deepEqual(await invoke(manageRoute("default"), { body: cancelRun }), {
    status: 200, payload: { ok: true },
  });
  const headers = { "content-type": "application/json" };
  assert.deepEqual(await invoke(sessionRoute("default"), { body: listSessions, headers }), {
    status: 200, payload: { ok: true, sessions: [direct] },
  });
  assert.equal((await invoke(sessionRoute("other"), { body: cancelSession, headers })).status, 400);
  assert.deepEqual(await invoke(sessionRoute("default"), { body: cancelSession, headers }), {
    status: 200, payload: { ok: true },
  });
  assert.deepEqual(calls, [
    { org: "default", body: listBlockers }, { org: "other", body: cancelRun }, { org: "default", body: cancelRun },
    { org: "default", body: listSessions }, { org: "other", body: cancelSession }, { org: "default", body: cancelSession },
  ]);
});

test("session selection requires an exact reference within the current scope", () => {
  const duplicate = { ...direct, reference: "session-other-copy", team_id: "team-two" };
  const unassigned = { ...direct, session_id: "unassigned", reference: "session-unassigned", team_id: null };
  const sessions = [direct, duplicate, unassigned];
  assert.deepEqual(visibleSessionControls(sessions, "team-two", direct.workflow_id), [duplicate]);
  assert.deepEqual(visibleSessionControls(sessions, "team-two", "other-workflow"), []);
  assert.deepEqual(visibleSessionControls(sessions), sessions);
  assert.equal(selectedSessionControl(sessions), undefined);
  assert.equal(selectedSessionControl(sessions, undefined, direct.session_id), undefined);
  assert.equal(selectedSessionControl(sessions, undefined, duplicate.reference), duplicate);
  assert.equal(selectedSessionControl([unassigned], undefined, duplicate.reference), undefined);
  assert.equal(selectedSessionControl([unassigned], duplicate.reference), undefined);
});

test("run requests stay in the selected organization and require confirmed results", async t => {
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;
  t.after(() => {
    globalThis.window = previousWindow;
    globalThis.document = previousDocument;
  });
  globalThis.window = { location: new URL("http://127.0.0.1:5173/o/other/workflow") };
  globalThis.document = { querySelector: () => ({ getAttribute: () => "test-boot-value" }) };

  const calls = [];
  let response;
  t.mock.method(globalThis, "fetch", async (url, request) => {
    calls.push([url, request.method, JSON.parse(request.body), request.signal]);
    assert.equal(request.headers.Authorization, "Bearer test-boot-value");
    return Response.json(response);
  });

  const signal = new AbortController().signal;
  response = { ok: true, runs: [run] };
  assert.deepEqual(await listRunControls("default", { proposal_id: id }, signal), [run]);
  response = { ok: true };
  await cancelManagedRun("default", run.run_id, run.version);
  await assert.rejects(listRunControls("default"), /did not return a run list/);
  response = {};
  await assert.rejects(cancelManagedRun("default", run.run_id, run.version), /did not confirm cancellation/);

  assert.deepEqual(calls, [
    [manageRoute("default"), "POST", listBlockers, signal],
    [manageRoute("default"), "POST", cancelRun, undefined],
    [manageRoute("default"), "POST", { action: "list" }, undefined],
    [manageRoute("default"), "POST", cancelRun, undefined],
  ]);
});

test("direct controls send a confirmed scoped revision and reject incomplete blocker lookups", async t => {
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;
  globalThis.window = { location: new URL("http://127.0.0.1:5173/o/other/workflow") };
  globalThis.document = { querySelector: () => ({ getAttribute: () => "test-boot-value" }) };
  t.after(() => {
    globalThis.window = previousWindow;
    globalThis.document = previousDocument;
  });

  let response;
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url, request) => {
    requests.push([url, JSON.parse(request.body), request.signal]);
    assert.equal(request.headers.Authorization, "Bearer test-boot-value");
    return Response.json(response);
  });

  const signal = new AbortController().signal;
  response = { ok: true, sessions: [direct] };
  assert.deepEqual(await listSessionControls("default", direct.team_id, signal), [direct]);
  await listSessionControls("default");

  response = { ok: true };
  await cancelDirectSession("default", direct);
  await cancelDirectSession("default", { ...direct, team_id: null });
  response = {};
  await assert.rejects(cancelDirectSession("default", direct), /did not confirm cancellation/);

  const affected = { ...direct, block_reason: "The session uses this role." };
  response = { ok: true, runs: [], sessions: [affected], open_sessions: 2 };
  const blockers = await listProposalBlockers("other", id, signal);
  assert.deepEqual(blockers, { runs: [], sessions: [affected], openSessions: 2 });
  assert.equal(canPromoteProposal(blockers.runs, false, blockers.sessions.length), false);
  response = { ok: true, runs: [] };
  await assert.rejects(listProposalBlockers("other", id), /valid session list/);
  response = { ok: true, sessions: [direct, { ...direct }] };
  await assert.rejects(listSessionControls("default"), /valid session list/);

  assert.deepEqual(requests, [
    [sessionRoute("default"), listSessions, signal],
    [sessionRoute("default"), { action: "list_sessions" }, undefined],
    [sessionRoute("default"), cancelSession, undefined],
    [sessionRoute("default"), { ...cancelSession, team_id: null }, undefined],
    [sessionRoute("default"), cancelSession, undefined],
    [manageRoute("other"), listBlockers, signal],
    [manageRoute("other"), listBlockers, undefined],
    [sessionRoute("default"), { action: "list_sessions" }, undefined],
  ]);
});

test("run controls keep legacy history organization-wide and shared workflows scoped to their owning team", () => {
  const cancelled = { ...run, run_id: "run-old", status: "cancelled", team_id: null, can_restart: true, health: "ended" };
  const peer = { ...run, run_id: "run-peer", team_id: "team-two" };
  assert.deepEqual(visibleRunControls([run, cancelled, peer], "team-one", "shared-workflow"), [run]);
  assert.deepEqual(visibleRunControls([run, cancelled, peer], undefined, "shared-workflow"), [run, cancelled, peer]);
  assert.deepEqual(visibleRunControls([run, cancelled, peer], undefined, "other-workflow"), []);
  assert.equal(canPromoteProposal(null, false), false);
  assert.equal(canPromoteProposal([], true), false);
  assert.equal(canPromoteProposal([peer], false), false);
  assert.equal(canPromoteProposal([], false), true);
});

test("run history retains a cancelled selection only while it belongs to the current view", () => {
  const cancelled = { ...run, status: "cancelled", can_cancel: false, can_restart: true };
  const peer = { ...run, run_id: "run-peer", team_id: "team-two" };
  const results = [cancelled, peer];

  assert.equal(selectedRunControl(results, null, undefined, undefined), peer);
  assert.equal(selectedRunControl(results, null, undefined, cancelled.run_id), cancelled);
  assert.equal(selectedRunControl(results, null, cancelled.run_id, peer.run_id), cancelled);
  assert.equal(selectedRunControl(results, peer.run_id, cancelled.run_id, undefined), peer);
  assert.equal(selectedRunControl([peer], null, cancelled.run_id, cancelled.run_id), peer);
  assert.equal(selectedRunControl([peer], cancelled.run_id, undefined, peer.run_id), undefined);
});

test("recovery prompts use scoped commands with constrained identifiers", () => {
  assert.match(runRecoveryPrompt("dev-org", run), /pipeline\.session_hook workflow recovery --org 'dev-org' --run 'run-123'/);
  const cancelled = { ...run, status: "cancelled", health: "ended", can_restart: true, revoked: true };
  assert.match(runRecoveryPrompt("dev-org", cancelled), /pipeline\.run_restart --org 'dev-org' --run-id 'run-123'/);
  assert.match(runRecoveryPrompt("dev-org", { ...cancelled, team_id: null }), /confirm the team with me before retrying with --team/);
  assert.equal(runRecoveryPrompt("dev-org", { ...run, revoked: true, health: "invalid" }), null);
  const legacy = runRecoveryPrompt("dev-org", { ...run, run_id: "QA run", reference: "rrref-" + "a".repeat(32) });
  assert.match(legacy, /run_restart --inspect/);
  assert.doesNotMatch(legacy, /QA run/);
  assert.match(runRecoveryPrompt("dev-org", { ...cancelled, health: "attention", can_restart: false }),
    /session_hook workflow recovery/);
  assert.equal(runRecoveryPrompt("dev-org", { ...run, run_id: "run-1'; echo" }), null);
  assert.equal(runRecoveryPrompt("dev-org\n", run), null);
  assert.equal(runRecoveryPrompt("--org", run), null);
});
