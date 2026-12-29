import assert from "node:assert/strict";
import test from "node:test";
import { claudeTickets, correctionPrompt, preparedPrompt, pastedAnswer, submitReply } from "../src/lib/claudeHandoff.ts";
import { modelLabel, providerNames, sourceLabel, availableModels, managedKey, resolveModel, selectionPayload, verifiedAuthorizationUrl } from "../src/lib/modelSelection.ts";

const request = { id: "f".repeat(32), model: "sonnet",
  prompt: "Design a small team for my community newsletter." };

test("a Claude request contains only copyable text, a model and its private ticket, never a launch command", () => {
  for (const model of ["opus", "sonnet", "haiku"]) {
    const task = { ...request, model };
    assert.equal(preparedPrompt(task, model).prompt, request.prompt);
    assert.doesNotMatch(task.prompt, /unsafe|--print| -p |--dangerously|token|https?:|studio_submit|studio_request/);
    assert.ok(!task.prompt.includes(request.id));
    assert.match(modelLabel({ provider: "claude-code", model }), /^[A-Z]/);
  }
  for (const invalid of [{ folder: "../project" }, { folder: "a".repeat(32) + "; echo" },
    { model: "sonnet; echo" }, { shell: "cmd" }, { id: "untrusted" }, { command: "run" },
    { shell: "powershell" }, { shell: "posix" }, { prompt: 5 }, { prompt: " " }, { model: "opus" }]) {
    assert.throws(() => preparedPrompt({ ...request, ...invalid }, "sonnet"));
  }
  assert.throws(() => preparedPrompt(undefined, "sonnet"));
  assert.throws(() => preparedPrompt({ ...request, model: "unknown" }, "unknown"));
  assert.doesNotMatch(providerNames["claude-code"], /terminal|command|code/i);
});

test("a copied reply can be plain text, a single Markdown block or a whole reply with introductory text", () => {
  const answer = '{"a":"b"}';
  const block = "\x60\x60\x60json\n" + answer + "\n\x60\x60\x60";
  assert.equal(pastedAnswer(answer), answer);
  assert.equal(pastedAnswer(block), answer);
  assert.equal(pastedAnswer(("Here you go.\n\n" + block + "\nDone.").replaceAll("\n", "\r\n")), answer);
  assert.equal(pastedAnswer(block.replace("json", "")), answer);
  assert.equal(pastedAnswer('{"a":1,"a":2}'), '{"a":1,"a":2}'); // Duplicates must reach the strict worker parser.
  for (const text of ["not JSON", "[]", "{bad}", "{}{}", block + "\n" + block, block + "\n{}",
    "\x60\x60\x60js\n{}\n\x60\x60\x60", request.prompt]) {
    assert.throws(() => pastedAnswer(text), /REFUSE_CLAUDE_RESULT/);
  }
  assert.throws(() => pastedAnswer("{" + "é".repeat(66000) + "}"), /REFUSE_CLAUDE_SIZE/);
  assert.doesNotMatch(correctionPrompt, /newsletter|https?:|studio_submit|terminal/);
});

test("returning after expiry renews only an identical prompt, keeping the pasted reply", async () => {
  const renewed = { ...request, id: "b".repeat(32) };
  const task = { ...request };
  const calls = [];
  const send = async (id, text) => {
    calls.push([id, text]);
    if (id === request.id) throw new Error("REFUSE_HANDOFF_EXPIRED");
    return { ok: true };
  };
  assert.deepEqual(await submitReply(task, "{}", send, async () => renewed), { ok: true });
  assert.deepEqual(calls, [[request.id, "{}"], [renewed.id, "{}"]]);
  assert.equal(task.id, renewed.id);
  for (const change of [{ prompt: "Different request" }, { model: "opus" }]) {
    calls.length = 0;
    await assert.rejects(submitReply({ ...request }, "{}", send, async () => ({ ...renewed, ...change })), /EXPIRED/);
    assert.deepEqual(calls, [[request.id, "{}"]]);
  }
});

test("cancelling during renewal releases a late ticket without sending the answer again", async () => {
  const renewal = Promise.withResolvers();
  const released = [];
  const sent = [];
  let first = true;
  const tickets = claudeTickets(async () => {
    if (!first) return renewal.promise;
    first = false;
    return { ...request };
  }, async id => { released.push(id); return true; });
  const task = await tickets.issue();
  const checking = submitReply(task, "{}", async id => {
    sent.push(id);
    throw new Error("REFUSE_HANDOFF_EXPIRED");
  }, tickets.issue);
  await Promise.resolve();
  const cancelled = tickets.cancel();
  const late = { ...request, id: "a".repeat(32) };
  renewal.resolve(late);
  await assert.rejects(checking, /REFUSE_CLAUDE_CANCELLED/);
  assert.equal(await cancelled, true);
  assert.deepEqual(released, [task.id, late.id]);
  assert.deepEqual(sent, [task.id]);
  await assert.rejects(tickets.issue(), /REFUSE_CLAUDE_CANCELLED/);
});

test("a lost renewal response or failed release cannot confirm cancellation", async () => {
  const pending = Promise.withResolvers();
  const tickets = claudeTickets(() => pending.promise, async () => true);
  const waiting = tickets.issue();
  const cancelled = tickets.cancel();
  pending.reject(new Error("response lost"));
  await assert.rejects(waiting, /response lost/);
  assert.equal(await cancelled, false);
  const unavailable = claudeTickets(async () => request, async () => false);
  await unavailable.issue();
  assert.equal(await unavailable.cancel(), false);
});

test("bad pastes, busy workers and changed model choices never trigger automatic re-submission", async () => {
  const never = async () => assert.fail("unexpected call");
  await assert.rejects(submitReply(request, "a fragment", never, never), /REFUSE_CLAUDE_RESULT/);
  for (const code of ["REFUSE_MODEL_CHANGED", "REFUSE_CLAUDE_RESULT", "REFUSE_BACKEND_BUSY"]) {
    await assert.rejects(submitReply(request, "{}", async () => { throw new Error(code); }, never), new RegExp(code));
  }
});

test("selecting Claude is an explicit local handoff, never a login or implicit fallback", () => {
  const local = { provider: "claude-code", model: "sonnet", choice: "c", revision: "r" };
  const row = { provider: local.provider, models: [local], installed: false, signed_in: false, handoff: true };
  const catalog = { providers: [row], default: { provider: local.provider, model: local.model } };
  assert.deepEqual(availableModels(catalog), [local]);
  assert.deepEqual(selectionPayload(resolveModel(catalog, [], null)), local);
  const picked = managedKey(local, local.revision);
  assert.equal(selectionPayload(resolveModel({ providers: [] }, [], picked)), undefined);
  assert.throws(() => verifiedAuthorizationUrl("claude-code", "https://auth.openai.com"));
  assert.deepEqual(availableModels({ providers: [{ ...row, handoff: false }] }), []);
});

test("Claude source distinguishes a requested model from an unverified paste", () => {
  const source = { provider: "claude-code", model: "opus" };
  assert.match(sourceLabel({ ...source, handoff: "manual" }), /Pasted reply.*Opus requested.*unverified/);
  assert.equal(sourceLabel(source), "Claude Opus");
});
