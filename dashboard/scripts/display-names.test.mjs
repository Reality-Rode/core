import test from "node:test";
import assert from "node:assert/strict";
import { displayName, faultLabel, timeLabel } from "../src/lib/displayNames.ts";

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
