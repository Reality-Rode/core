import assert from "node:assert/strict";
import { test } from "node:test";
import { randomUUID } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";
import { studioJobs } from "../server/studioJobs.ts";
import { geminiSession, generation, pendingDraft } from "../src/lib/studioJobs.ts";

test("one generation per ticket, bound to command, body and organization with bounded result retention", async () => {
  const jobs = studioJobs(25);
  const id = randomUUID();
  let calls = 0;
  const { promise, resolve } = Promise.withResolvers();
  const submit = (body = "{}") => jobs.submit("alpha", "draft", id, body, () => { calls++; return promise; });
  assert.equal(submit().status, 202);
  assert.equal(submit().status, 202);
  assert.equal(submit("changed").status, 409);
  assert.equal(jobs.status("beta", "draft", id).status, 404);
  assert.equal(jobs.status("alpha", "refine", id).status, 404);
  assert.equal(jobs.status("alpha", "draft", "invalid").status, 400);
  assert.equal(jobs.submit("alpha", "stage", id, "{}", submit).status, 400);
  assert.equal(jobs.submit("alpha", "refine", randomUUID(), "{}", submit).status, 503);
  await sleep(35);
  assert.equal(jobs.status("alpha", "draft", id).status, 202);
  const failure = { status: 400, payload: { ok: false, error: "REFUSE_RESULT" } };
  resolve(failure);
  await sleep(0);
  assert.deepEqual(submit(), failure);
  assert.deepEqual(jobs.status("alpha", "draft", id), failure);
  assert.equal(calls, 1);
  await sleep(40);
  assert.equal(jobs.status("alpha", "draft", id).status, 404);
});

test("a worker failure releases the slot without exposing the underlying exception", async () => {
  const jobs = studioJobs();
  const id = randomUUID();
  jobs.submit("alpha", "shadow/scenarios", id, "{}", () => { throw new Error("private"); });
  await sleep(0);
  assert.deepEqual(jobs.status("alpha", "shadow/scenarios", id),
    { status: 503, payload: { ok: false, error: "REFUSE_BACKEND" } });
  assert.equal(jobs.submit("alpha", "draft", randomUUID(), "{}", async () => ({
    status: 200, payload: { ok: true },
  })).status, 202);
});

function browser(t, handler) {
  const storage = new Map();
  globalThis.window = { location: { search: "?group=first" } };
  globalThis.sessionStorage = {
    getItem: key => storage.get(key),
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key),
  };
  t.mock.method(globalThis, "fetch", handler);
  t.after(() => { delete globalThis.window; delete globalThis.sessionStorage; });
  return storage;
}

test("lost acknowledgement and temporary polling failure never resend the prompt", async t => {
  const calls = [];
  const storage = browser(t, async (url, init) => {
    calls.push({ url, init });
    if (calls.length === 1 || calls.length === 3) throw new TypeError("Offline");
    if (calls.length === 2) return Response.json({ ok: false, error: "REFUSE_JOB_EXPIRED" }, { status: 404 });
    return Response.json({ ok: true, draft: "result" });
  });
  const result = await generation("alpha", "test", "draft", { prompt: "private" }, new AbortController().signal);
  assert.equal(result.draft, "result");
  assert.deepEqual(calls.map(call => call.url.split("/author/")[1]), ["draft", "jobs/status", "jobs/status", "jobs/status"]);
  for (const { init } of calls.slice(1)) {
    assert.deepEqual(JSON.parse(init.body), { command: "draft", id: calls[0].init.headers["X-Studio-Job"] });
  }
  assert.equal(storage.size, 0);
});

for (const command of ["draft", "refine", "shadow/scenarios"]) {
  test(`${command} resumes after interruption with no saved text or duplicate submission`, async t => {
    const controller = new AbortController();
    const input = { prompt: "private.example", kind: "role" };
    const calls = [];
    const storage = browser(t, async (url, init) => {
      calls.push(url);
      if (calls.length === 1) {
        controller.abort();
        return Response.json({ ok: true, pending: true }, { status: 202 });
      }
      return Response.json({ ok: true, value: 42 });
    });
    await assert.rejects(generation("alpha", "token", command, input, controller.signal), { name: "AbortError" });
    assert.equal(storage.size, 1);
    assert.doesNotMatch(JSON.stringify([...storage]), /private|token/);
    assert.equal(pendingDraft("alpha"), command === "draft");
    assert.equal(pendingDraft("beta"), false);
    window.location.search = "?group=second";
    assert.equal(pendingDraft("alpha"), false);
    window.location.search = "?group=first&tab=roles";
    const resumed = await generation("alpha", "token", command, command === "draft" ? undefined : input, new AbortController().signal);
    assert.equal(resumed.value, 42);
    assert.deepEqual(calls, [`/api/orgs/alpha/author/${command}`, "/api/orgs/alpha/author/jobs/status"]);
    assert.equal(storage.size, 0);
  });
}

test("trying a different example while busy preserves the original Shadowing ticket", async t => {
  const first = new AbortController();
  const second = new AbortController();
  const calls = [];
  browser(t, async (url, init) => {
    calls.push(JSON.parse(init.body));
    if (calls.length === 1) {
      first.abort();
      return Response.json({ ok: true, pending: true }, { status: 202 });
    }
    if (calls.length === 2) return Response.json({ ok: false, error: "REFUSE_BACKEND_BUSY" }, { status: 503 });
    return Response.json({ ok: true, scenarios: [] });
  });
  const ask = (brief, controller) => generation("alpha", "token", "shadow/scenarios", { brief }, controller.signal);
  await assert.rejects(ask("first", first), { name: "AbortError" });
  await assert.rejects(ask("second", second), /REFUSE_BACKEND_BUSY/);
  await ask("first", second);
  assert.equal(calls[2].command, "shadow/scenarios");
  assert.ok(calls[2].id);
});

test("switching draft models while the worker is busy preserves the original ticket and result source", async t => {
  const original = new AbortController();
  const calls = [];
  const source = { provider: "gemini", model: "shared" };
  const storage = browser(t, async (url, init) => {
    const data = JSON.parse(init.body);
    calls.push({ url, data, ticket: init.headers["X-Studio-Job"] });
    if (calls.length === 1) {
      original.abort();
      return Response.json({ ok: true, pending: true }, { status: 202 });
    }
    if (calls.length === 2) return Response.json({ ok: false, error: "REFUSE_BACKEND_BUSY" }, { status: 503 });
    return Response.json({ ok: true, draft: { artifact_markdown: "Synthetic result" }, source });
  });
  const draft = (input, signal = new AbortController().signal) => generation("alpha", "token", "draft", input, signal);
  const prompt = "Fixture with unsaved text.";
  await assert.rejects(draft({ ...source, choice: "first", revision: "a", prompt }, original.signal), { name: "AbortError" });
  await assert.rejects(draft({ ...source, provider: "codex-local", choice: "second", revision: "b", prompt }), /REFUSE_BACKEND_BUSY/);
  assert.equal(pendingDraft("alpha"), true);
  assert.equal(storage.size, 1);
  assert.deepEqual((await draft(undefined)).source, source);
  assert.equal(calls[0].data.provider, "gemini");
  assert.equal(calls[1].data.provider, "codex-local");
  assert.equal(calls[1].data.prompt, calls[0].data.prompt);
  assert.notEqual(calls[1].ticket, calls[0].ticket);
  assert.deepEqual(calls[2].data, { id: calls[0].ticket, command: "draft" });
  assert.equal(storage.size, 0);
});

test("Google sign-in binds generation in this tab without including its binding in the model input", async t => {
  let header;
  const storage = browser(t, async (_url, init) => {
    assert.deepEqual(JSON.parse(init.body), { provider: "gemini", prompt: "synthetic" });
    assert.equal(init.headers["X-Studio-Session"], header);
    return Response.json({ ok: true });
  });
  assert.deepEqual(geminiSession(), {});
  header = geminiSession(true)["X-Studio-Session"];
  assert.match(header, /^[0-9a-f-]{36}$/);
  assert.equal(storage.get("studio-google-tab"), header);
  await generation("alpha", "token", "draft", { provider: "gemini", prompt: "synthetic" }, new AbortController().signal);
  const reloaded = await import("../src/lib/studioJobs.ts?reload");
  assert.equal(reloaded.geminiSession()["X-Studio-Session"], header);
});
