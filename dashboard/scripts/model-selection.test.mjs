import assert from "node:assert/strict";
import test from "node:test";
import { geminiSetupRequest } from "../src/lib/geminiSetup.ts";
import {
  exactSelection, legacyKey, managedKey, resolveModel, selectionPayload, sourceLabel, verifiedAuthorizationUrl,
} from "../src/lib/modelSelection.ts";

const codex = { provider: "codex-local", model: "shared", choice: "codex-choice", revision: "1", verified: true };
const gemini = { provider: "gemini", model: "shared", choice: "gemini-choice", revision: "2", verified: false };
const connection = (model, patch = {}) => ({
  provider: model.provider, installed: true, signed_in: true, login_pending: false, refusal: null, models: [model], ...patch,
});
const catalog = (providers, initial = null) => ({ ok: true, providers, default: initial });
const connected = catalog([connection(codex), connection(gemini)]);
const offline = [{ id: "mock", label: "Mock", available: true }];

test("Gemini setup reads only an approved, bounded JSON file and forwards only the desktop registration", async () => {
  const registration = { client_id: "test.apps.googleusercontent.com", project_id: "garden-project", client_secret: "example" };
  const data = { installed: { ...registration, token_uri: "https://example.invalid", redirect_uris: ["http://localhost"] } };
  let reads = 0;
  const file = { name: "google.json", size: 512, text: async () => { reads++; return JSON.stringify(data); } };
  await assert.rejects(geminiSetupRequest(file, false), /REFUSE_GEMINI_CLIENT/);
  await assert.rejects(geminiSetupRequest({ ...file, size: 17000 }, true), /REFUSE_GEMINI_CLIENT/);
  await assert.rejects(geminiSetupRequest({ ...file, name: "example.txt" }, true), /REFUSE_GEMINI_CLIENT/);
  assert.equal(reads, 0);
  assert.deepEqual(await geminiSetupRequest(file, true), { consent: true, client: { installed: registration } });
  for (const body of ["sensitive-contents", JSON.stringify({ web: registration }), JSON.stringify({ installed: { ...registration, client_id: "other" } })]) {
    await assert.rejects(geminiSetupRequest(new File([body], "example.json"), true), { message: "REFUSE_GEMINI_CLIENT" });
  }
});

test("one picker distinguishes shared names and switches Codex to Gemini and back", () => {
  assert.notEqual(sourceLabel(codex), sourceLabel(gemini));
  assert.notEqual(managedKey(codex, codex.revision), managedKey(gemini, gemini.revision));
  for (const model of [codex, gemini, codex]) {
    const value = managedKey(model, model.revision);
    assert.deepEqual(selectionPayload(resolveModel(connected, offline, value)), exactSelection(model));
  }
  assert.deepEqual(selectionPayload(resolveModel(connected, offline, legacyKey("mock"))), { provider: "mock" });
});

test("an explicit choice wins over defaults, and a missing model never reroutes", () => {
  const active = catalog(connected.providers, { provider: "gemini", model: "shared" });
  assert.equal(resolveModel(active, offline, null, "mock").model, gemini);
  assert.equal(resolveModel(active, offline, managedKey(codex, codex.revision), "mock").model, codex);
  assert.equal(resolveModel(connected, [], null).model, undefined);
  assert.deepEqual(selectionPayload(resolveModel(connected, offline, null, "mock")), { provider: "mock" });

  const unavailable = catalog([connection(codex), connection(gemini, { signed_in: false })], active.default);
  const pending = catalog([connection(codex), connection(gemini, { login_pending: true })], active.default);
  const changed = catalog([connection(codex), connection({ ...gemini, revision: "3" })], active.default);
  for (const state of [unavailable, pending, changed]) {
    const current = resolveModel(state, offline, managedKey(gemini, gemini.revision), "mock");
    assert.equal(current.unavailable, true);
    assert.equal(selectionPayload(current), undefined);
    assert.equal(resolveModel(state, offline, managedKey(codex, codex.revision)).model, codex);
  }
  assert.equal(selectionPayload(resolveModel(unavailable, offline, null, "mock")), undefined);
});

test("sign-in addresses only open the provider’s existing HTTPS origins", () => {
  assert.equal(verifiedAuthorizationUrl("gemini", "https://accounts.google.com/o/oauth2/auth"), "https://accounts.google.com/o/oauth2/auth");
  assert.equal(verifiedAuthorizationUrl("codex-local", "https://auth.openai.com/authorize"), "https://auth.openai.com/authorize");
  assert.equal(verifiedAuthorizationUrl("codex-local", "https://chatgpt.com/auth"), "https://chatgpt.com/auth");
  for (const url of ["http://accounts.google.com", "https://accounts.google.com.evil.invalid", "https://x:x@accounts.google.com",
    "https://accounts.google.com:444", "https://auth.openai.com", "javascript:alert(1)", "/authorize"]) {
    assert.throws(() => verifiedAuthorizationUrl("gemini", url), /unsupported sign-in address/);
  }
  assert.throws(() => verifiedAuthorizationUrl("codex-local", "https://accounts.google.com/auth"), /unsupported sign-in address/);
});
