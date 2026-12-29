import assert from "node:assert/strict";
import test from "node:test";
import { claudeCommand, pastedAnswer } from "../src/lib/claudeHandoff.ts";
import { sourceLabel, availableModels, managedKey, resolveModel, selectionPayload, verifiedAuthorizationUrl } from "../src/lib/modelSelection.ts";

const request = { id: "f".repeat(32), folder: "a".repeat(32), model: "sonnet", shell: "powershell",
  prompt: "Private task with $(unsafe) and 'shell syntax'." };

test("the interactive command uses a fixed local config and no request text or credentials", () => {
  for (const shell of ["powershell", "posix"]) {
    for (const model of ["opus", "sonnet", "haiku"]) {
      const text = claudeCommand({ ...request, shell, model });
      assert.match(text, /--strict-mcp-config --mcp-config \.\/connection.json/);
      assert.match(text, /--permission-mode default --no-chrome --settings \.\/settings.json/);
      assert.ok(text.includes("--model " + model));
      assert.ok(text.includes(request.folder));
      assert.ok(!text.includes(request.id));
      assert.doesNotMatch(text, /unsafe|Private task|--print| -p |--dangerously|token|https?:/);
    }
  }
  for (const invalid of [{ folder: "../project" }, { folder: "a".repeat(32) + "; echo" },
    { model: "sonnet; echo" }, { shell: "cmd" }, { id: "untrusted" }]) {
    assert.throws(() => claudeCommand({ ...request, ...invalid }));
  }
  assert.equal(claudeCommand({ ...request, folder: null }), null);
});

test("manual JSON replies support one Markdown fence and are bounded before transport", () => {
  assert.equal(pastedAnswer("\x60\x60\x60json\n{\"a\":\"b\"}\n\x60\x60\x60"), '{"a":"b"}');
  assert.throws(() => pastedAnswer("not JSON"));
  assert.throws(() => pastedAnswer("{" + "é".repeat(66000) + "}"));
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
  assert.match(sourceLabel({ ...source, handoff: "manual" }), /unverified.*requested opus/);
  assert.match(sourceLabel({ ...source, handoff: "terminal" }), /Claude Code.*requested opus/);
});
