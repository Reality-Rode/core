import assert from "node:assert/strict";
import test from "node:test";
import { geminiSetupRequest } from "../src/lib/geminiSetup.ts";
import {
  billingNote, claudeCodeState, exactSelection, legacyKey, managedKey, optionLabel, pasteAlternative, providerError, providerNames,
  resolveModel, selectionPayload, sourceLabel, verifiedAuthorizationUrl,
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

const automatic = { provider: "claude-local", model: "sonnet", choice: "auto-choice", revision: "3", verified: false };
const paste = { provider: "claude-code", model: "sonnet", choice: "paste-choice", revision: "interactive", verified: false };
const pasteRow = connection(paste, { installed: false, signed_in: false, handoff: true });

test("the two Claude choices are named apart everywhere", () => {
  assert.equal(providerNames["claude-local"], "Claude Code (automatic)");
  assert.equal(providerNames["claude-code"], "Claude chat (copy and paste)");
  assert.notEqual(optionLabel(automatic), optionLabel(paste));
  assert.equal(optionLabel({ ...automatic, model: "claude-sonnet-5-6" }), "claude-sonnet-5-6 · Claude Code");
  assert.notEqual(sourceLabel(automatic), sourceLabel(paste));
  assert.throws(() => verifiedAuthorizationUrl("claude-local", "https://claude.ai/"), /unsupported sign-in address/);
});

test("each Claude Code state has one next step, and only ready has none", () => {
  const state = patch => claudeCodeState(connection(automatic, { signed_in: false, ...patch }));
  assert.equal(state({ installed: false, refusal: "REFUSE_NOT_INSTALLED" }).label, "Not installed");
  assert.equal(state({ refusal: "REFUSE_CLI_VERSION" }).command, "claude update");
  assert.equal(state({ refusal: "REFUSE_SIGNED_OUT" }).command, "claude auth login");
  assert.equal(state({ refusal: "REFUSE_AUTH_POLICY" }).label, "Account not supported");
  assert.deepEqual(state({ signed_in: true }), { label: "Ready" });
  for (const refusal of ["REFUSE_LAUNCH", "REFUSE_TOOL_ISOLATION", "REFUSE_MANAGED_SETTINGS", "REFUSE_UNKNOWN", null]) {
    assert.equal(state({ refusal }).label, "Not working");
    assert.ok(state({ refusal }).next);
  }
  assert.ok(claudeCodeState(undefined).next);
  assert.match(billingNote(connection(automatic, { billing: "subscription" })), /subscription/);
  assert.match(billingNote(connection(automatic, { billing: "api" })), /pay for each request/);
  assert.equal(billingNote(connection(automatic)), "");
});

test("Claude Code errors keep other providers’ wording unchanged", () => {
  assert.notEqual(providerError("REFUSE_SIGNED_OUT", "claude-local"), providerError("REFUSE_SIGNED_OUT"));
  for (const code of ["REFUSE_SIGNED_OUT", "REFUSE_AUTH_EXPIRED", "REFUSE_AUTH_POLICY"]) {
    assert.match(providerError(code, "claude-local"), /claude auth login/);
  }
  assert.equal(providerError("REFUSE_SIGNED_OUT", "gemini"), providerError("REFUSE_SIGNED_OUT"));
});

test("copy and paste is offered for the same model but never chosen for the user", () => {
  const value = managedKey(automatic, automatic.revision);
  const signedOut = catalog([connection(automatic, { signed_in: false, models: [] }), pasteRow],
    { provider: "claude-local", model: "sonnet" });
  const current = resolveModel(signedOut, offline, value);
  assert.equal(current.unavailable, true);
  assert.equal(selectionPayload(current), undefined);
  assert.equal(pasteAlternative(signedOut, value), paste);
  assert.equal(pasteAlternative(signedOut, managedKey(codex, codex.revision)), undefined);
  // Claude Code also lists exact names, which copy and paste does not have.
  const pasteModels = ["sonnet", "opus", "haiku"].map(model => ({ ...paste, model }));
  const all = catalog([connection(automatic), connection(paste, { signed_in: false, handoff: true, models: pasteModels })]);
  for (const [model, expected] of [["sonnet", "sonnet"], ["claude-opus-5-6", "opus"], ["claude-haiku-5-5", "haiku"], ["claude-new-1", "sonnet"]]) {
    assert.equal(pasteAlternative(all, managedKey({ ...automatic, model }, "3")).model, expected);
  }
  for (const other of ["", "not json", legacyKey("mock")]) assert.equal(pasteAlternative(signedOut, other), undefined);
});

test("saved copy and paste choices still open the paste path", () => {
  const saved = catalog([connection(automatic), pasteRow], { provider: "claude-code", model: "sonnet" });
  assert.equal(resolveModel(saved, offline, null).model, paste);
  assert.equal(resolveModel(saved, offline, managedKey(paste, paste.revision)).model, paste);
});
