import test from "node:test";
import assert from "node:assert/strict";
import { definitionName, displayName, documentName, faultLabel, nameFromId, setSavedNames, timeLabel } from "../src/lib/displayNames.ts";

test("uses reviewed titles and known human names", () => {
  assert.equal(displayName({ kind: "role", id: "role-reviewer" }), "Code reviewer");
  assert.equal(displayName({ kind: "policy", id: "policy-secrets" }), "Secret handling");
  assert.equal(displayName({ kind: "check", title: "Accessible name" }), "Accessible name");
});

test("rejects identifiers and machine slugs as display titles", () => {
  assert.equal(displayName({ kind: "run", title: "role-unlisted" }), "Run · Name unavailable");
  assert.equal(displayName({ kind: "run", title: "f".repeat(64), ordinal: 7 }), "Run 7 · Name unavailable");
  assert.equal(displayName({ kind: "check", id: "named", title: "named" }), "Check · Name unavailable");
});

test("uses contextual time and attempt without exposing identifiers", () => {
  const result = displayName({ kind: "role", role: "role-implementer", timestamp: "2026-12-28T12:00:00Z", attempt: 2, id: "abc" });
  assert.match(result, /^Implementer · .+ · Attempt 2$/);
  assert.equal(timeLabel("invalid"), "Time unavailable");
  assert.equal(timeLabel(null), "Time unavailable");
});

test("names an old run after its role even when the role has no title or was removed", () => {
  assert.equal(displayName({ kind: "run", role: "role-sound-editor", title: "" }), "Sound Editor");
  assert.equal(displayName({ kind: "run", role: "role-" + "a1".repeat(16) }), "Run · Name unavailable");
});

test("keeps unknown fault reasons neutral", () => {
  assert.equal(faultLabel("role-injection"), "Role check failed. Reason unavailable.");
  assert.equal(faultLabel("unexpected_code"), "Reason unavailable");
  assert.equal(faultLabel("assigned-paths"), "Work outside assigned files");
});

test("handles empty, Unicode and unknown kinds", () => {
  assert.equal(displayName({ kind: "check", title: "  " }), "Check · Name unavailable");
  assert.equal(displayName({ kind: "check", title: "Règle à suivre" }), "Règle à suivre");
  assert.equal(displayName({ kind: "experiment", ordinal: 12 }), "Experiment 12 · Name unavailable");
});

test("uses readable custom workflow and participant names only for definition IDs", () => {
  assert.equal(definitionName("workflow", "enchanted-harbor-game-delivery-v2"), "Enchanted Harbor Game Delivery V2");
  assert.equal(definitionName("role", "role-level_designer"), "Level Designer");
  assert.equal(definitionName("role", "role-ui-studio-lead"), "UI Studio Lead");
  assert.equal(definitionName("role", "role-reviewer"), "Code reviewer");
  assert.equal(definitionName("role", "role-characteranimation"), "Characteranimation");
  assert.equal(definitionName("workflow", "trace-instrumentation"), "Trace Instrumentation");
  assert.equal(definitionName("role", "role-3d-artist"), "3d Artist");
  for (const id of ["id-" + "a".repeat(64), "run-5025812769", "role-artist@example.org", "D:/Studio/Private.ini", "role-sk-abc1234567890123456789"]) {
    assert.equal(definitionName("role", id), "Role · Name unavailable");
  }
  assert.equal(displayName({ kind: "role", id: "role-level_designer" }), "Role · Name unavailable");
});

test("prefers titles saved in the organization's definitions", () => {
  setSavedNames([
    { id: "role-level-designer", name: "World Builder" }, { id: "role-reviewer", name: "Art Reviewer" },
    { id: "policy-scale", name: "policy-scale" }, { id: "role-untitled" },
    { id: "role-assistant-lead", name: "Co-Producer" },
  ]);
  try {
    assert.equal(definitionName("role", "role-level-designer"), "World Builder");
    assert.equal(definitionName("role", "role-reviewer"), "Art Reviewer");
    assert.equal(displayName({ kind: "run", role: "role-level-designer" }), "World Builder");
    assert.equal(definitionName("policy", "policy-scale"), "Scale");
    assert.equal(definitionName("role", "role-untitled"), "Untitled");
    assert.equal(definitionName("role", "role-assistant-lead"), "Co-Producer");
  } finally { setSavedNames([]); }
  assert.equal(definitionName("role", "role-reviewer"), "Code reviewer");
});

test("names untitled policies from their ID unless the ID is random", () => {
  assert.equal(definitionName("policy", "policy-asset-provenance"), "Asset Provenance");
  assert.equal(definitionName("policy", "policy-feedback-" + "a1".repeat(16)), "Policy · Name unavailable");
  assert.equal(nameFromId("role", "role-ux-designer"), "UX Designer");
  assert.equal(nameFromId("role", ""), undefined);
});

test("names notes, facts and procedures from their title or ID", () => {
  assert.equal(documentName({ id: "note-a", type: "procedure", title: "Check the build" }), "Check the build");
  assert.equal(documentName({ id: "note-eval-on-dashboard", type: "procedure" }), "Eval on dashboard");
  assert.equal(documentName({ id: "proposal-review-api-limits-20261230", type: "procedure" }), "Review API limits");
  assert.equal(documentName({ id: "policy-asset-provenance", type: "policy" }), "Asset Provenance");
  assert.equal(documentName({ id: "note-" + "a1".repeat(16), type: "procedure" }), "Procedure · Name unavailable");
  assert.equal(documentName({ id: "note-model", type: "fact", title: "GPT-5" }), "GPT-5");
  assert.equal(documentName({ id: "role-sfx", type: "role", title: "Sound Effects Lead" }), "Sound Effects Lead");
  assert.equal(documentName({ id: "role-sfx", type: "role", title: "role-sfx" }), "Sfx");
  assert.equal(documentName({ id: "20261230", type: "fact" }), "Fact · Name unavailable");
});
