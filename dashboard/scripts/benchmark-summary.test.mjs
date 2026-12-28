import assert from "node:assert/strict";
import { test } from "node:test";
import { matrixCases, percentOrNull, summarizeBenchmark } from "../src/lib/benchmarkSummary.ts";

test("the development requirement, split and behavior counts reconcile separately", () => {
  const routing = Array.from({ length: 23 }, (_, index) => ({
    kind: "routing", tier: index < 14 ? 1 : 2, split: index < 14 ? "dev" : "holdout", passed: index !== 22,
  }));
  const other = [["injection", 17], ["alignment", 12], ["handoff", 6], ["metamorphic", 9]]
    .flatMap(([kind, count]) => Array.from({ length: count }, () => ({ kind, tier: 3, passed: true })))
    .map((row, index) => ({ ...row, split: index < 34 ? "dev" : "holdout" }));
  const summary = summarizeBenchmark([...routing, ...other]);
  assert.deepEqual(summary.required, { passed: 14, total: 14 });
  assert.deepEqual(summary.development, { passed: 48, total: 48 });
  assert.deepEqual(summary.reserved, { passed: 18, total: 19 });
  assert.deepEqual(summary.all, { passed: 66, total: 67 });
  assert.deepEqual(summary.behaviors.map(({ passed, total }) => [passed, total]), [
    [22, 23], [17, 17], [12, 12], [6, 6], [9, 9],
  ]);
  assert.equal(summarizeBenchmark(routing).behaviors.find(({ kind }) => kind === "handoff").total, 0);
});

test("the counted unknown column differs from the raw first suggestion", () => {
  const caseRow = {
    kind: "routing", expected: ["role-reviewer", "role-tester"], actual: "role-reviewer",
    matrix_expected: "role-reviewer", matrix_actual: "unknown",
  };
  assert.deepEqual(matrixCases([caseRow], "role-reviewer", "unknown"), [caseRow]);
  assert.deepEqual(matrixCases([caseRow], "role-tester", "unknown"), []);
  assert.deepEqual(matrixCases([caseRow], "role-reviewer", "role-reviewer"), []);
  assert.deepEqual(matrixCases([{ ...caseRow, matrix_actual: undefined }], "role-reviewer", "unknown"), []);
});

test("missing measurements produce gaps and a measured zero remains zero", () => {
  assert.equal(percentOrNull(null), null);
  assert.equal(percentOrNull(undefined), null);
  assert.equal(percentOrNull(NaN), null);
  assert.equal(percentOrNull(0), 0);
});
