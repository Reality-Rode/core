import assert from "node:assert/strict";
import { test } from "node:test";
import { checkTime, groupAttempts, groupSources, latestFailures, searchChecks } from "../src/lib/checkLists.ts";

const run = {
  source: "live_run", agent_id: "role-reviewer", task_id: "review-task",
  faults: ["verification", "assigned-paths"], passed: false,
};
const early = { ...run, occurred_at: "2026-12-25T20:15:00Z" };
const late = { ...run, occurred_at: "2026-12-28T20:15:00Z" };
const undated = { ...run, occurred_at: "invalid" };
const pass = { ...late, passed: true, faults: [] };
const practice = { ...late, source: "role_check" };

test("review replays are a separate source from activity and role checks", () => {
  const review = {...pass, source: "review-replay", case_group: "a"};
  assert.equal(groupAttempts([review, {...review, case_group: "b"}]).length, 2);
  assert.deepEqual(groupSources([run, practice, review]).get("review-replay"), [review]);
});

test("recent live failures use real dates and keep undated rows", () => {
  const rows = [undated, early, practice, late, pass];
  assert.deepEqual(latestFailures(rows, "live_run"), [late, early, undated]);
  assert.deepEqual(latestFailures(rows, "live_run", 1), [late]);
  assert.equal(checkTime(undated), undefined);
});

test("grouping preserves opposite attempts and counts each record once", () => {
  const groups = groupAttempts([early, practice, pass]);
  assert.deepEqual(groups.map((group) => group.rows), [[pass, early], [practice]]);
  assert.equal(groups[0].rows.filter((row) => !row.passed).length, 1);
});

test("completion, controls, shadowing and unknown legacy rows stay in separate groups", () => {
  const rows = [
    run, practice, { ...run, source: "completion" }, { ...run, source: undefined },
    { ...run, source: "verification" }, { ...run, source: "future-source" }, { ...run, source: "shadowing" }, { ...run, source: "portability" }, { ...run, source: "trial" },
  ];
  const groups = groupSources(rows);
  assert.deepEqual([...groups.keys()], ["live_run", "role_check", "completion", "unknown", "verification", "shadowing", "portability", "trial"]);
  assert.deepEqual(groups.get("unknown"), [rows[3], rows[5]]);
});

test("search ranks exact references ahead of text and searches legacy technical terms", () => {
  const views = [
    { title: "Review Example", purpose: "A check of reviewer assignment", ref: "run-10", technical: [] },
    { title: "Role suggestion", purpose: "", ref: "example", technical: [{ label: "Fault code", value: "verification" }] },
  ].map((view) => ({ expectedText: "", observedText: "", reason: "", ...view }));
  assert.equal(searchChecks(views, ""), views);
  assert.deepEqual(searchChecks(views, "  EXAMPLE "), [views[1], views[0]]);
  assert.deepEqual(searchChecks(views, "verification"), [views[1]]);
});
