import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  changedSinceReview, holdReason, reviewedApproval, roleChangedWarning, runInOrder, sameChange,
} from "../src/lib/bulkProposals.ts";

const role = "role-example.md";
const roleDiff = (id, context = "") =>
  `--- a/${role}\n+++ b/${role}\n@@ -1,3 +1,4 @@\n required_ids:\n${context}+- ${id}\n`;

function detail(id, { proposal = {}, ...rest } = {}) {
  const policy = "policy-" + id;
  return {
    ok: true,
    proposal: {
      id, status: "staged", kind: "policy", target_id: policy, target_relpath: policy + ".md", attach_roles: ["role-example"],
      created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", author: "test", summary: id, warnings: [],
      security_weakening_detected: false, ...proposal,
    },
    artifact_markdown: "Rule " + id,
    diffs: { [policy + ".md"]: "@@ -0,0 +1 @@\n+Rule " + id, [role]: roleDiff(policy) },
    warnings: [], security_weakening_detected: false,
    dry_run_summary: { newly_failing: [] },
    ...rest,
  };
}
const clear = { runs: 0, sessions: 0 };
const nameOf = proposal => proposal.summary;
const hold = (item, others = [], blockers = clear) =>
  holdReason({ detail: item, blockers }, [item.proposal, ...others.map(other => other.proposal)], "alpha", nameOf);

test("a proposal is held back unless its whole review allows approval", () => {
  assert.equal(hold(detail("one"), [detail("two")]), null);
  assert.match(holdReason({ error: "Offline" }, [], "alpha", nameOf), /Could not load.*Offline/);
  assert.match(hold(detail("one", { proposal: { status: "discarded" } })), /already discarded/);
  assert.match(hold(detail("one", { security_weakening_detected: true })), /Open it to confirm/);
  assert.match(hold(detail("one"), [], null), /Could not check/);
  assert.match(hold(detail("one"), [], { runs: 0, sessions: 1 }), /in progress/);
  assert.match(hold(detail("one", { restore_outdated: true })), /Discard it and restore again/);
  assert.match(hold(detail("one", { live_changed: true })), /changed after this was staged/);
  const rival = detail("two", { proposal: { target_relpath: "policy-one.md" } });
  assert.match(hold(detail("one"), [rival]), /“two” replaces the same policy/);
});

test("owner-reviewed proposals need their own organization and a current review", () => {
  const scoped = (organization_id, rest) => detail("feedback-one", { proposal: { feedback_scope: { organization_id } }, ...rest });
  const feedback_review_revision = "a".repeat(64);
  assert.equal(hold(scoped("alpha", { feedback_review_revision })), null);
  assert.match(hold(scoped("beta", { feedback_review_revision })), /another organization/);
  assert.match(hold(scoped("alpha")), /review is incomplete/);
  assert.equal(hold(scoped("alpha", { feedback_review_error: "The role changed." })), "The role changed.");
  assert.match(hold(scoped("alpha", { feedback_review_revision, security_weakening_detected: true })), /cannot be approved/);
});

test("a moved diff is accepted only when it adds nothing to what was reviewed", () => {
  const reviewed = detail("two");
  const changed = new Set([role]);
  const moved = { ...reviewed.diffs, [role]: roleDiff("policy-two", " - policy-one\n") };
  const current = (rest = {}) => ({ ...detail("two"), diffs: moved, ...rest });
  assert.equal(sameChange(reviewed, current({ warnings: [roleChangedWarning] }), changed), true);
  assert.equal(sameChange(reviewed, current(), new Set()), false, "the batch did not edit this file");
  assert.equal(sameChange(reviewed, current({ warnings: ["Another role already requires this rule."] }), changed), false);
  assert.equal(sameChange(reviewed, current({ artifact_markdown: "Another rule" }), changed), false);
  assert.equal(sameChange(reviewed, current({ security_weakening_detected: true }), changed), false);
  assert.equal(sameChange(reviewed, current({ dry_run_summary: { newly_failing: ["check"] } }), changed), false);
  assert.equal(sameChange(reviewed, current({ feedback_review_error: "Changed" }), changed), false);
  assert.equal(sameChange(reviewed, current({ diffs: { ...moved, "role-other.md": "@@\n+x" } }), changed), false);
  assert.equal(sameChange(reviewed, current({ diffs: { ...moved, [role]: moved[role] + "-- policy-one\n" } }), changed), false);
  assert.equal(sameChange(reviewed, current({ proposal: { ...reviewed.proposal, status: "promoted" } }), changed), false);
});

test("approvals run in order, recheck shared files and continue after a failure", async () => {
  const reviewed = ["one", "two", "three", "four"].map(id => detail(id));
  reviewed[3].diffs = { "policy-four.md": "@@\n+Rule four" };
  const approved = [];
  const loaded = [];
  const results = {};
  const approve = reviewedApproval(async id => {
    loaded.push(id);
    const item = reviewed.find(entry => entry.proposal.id === id);
    const diff = id === "three" ? moved => moved + "-- policy-one\n" : moved => moved;
    return { ...item, revision: "fresh", diffs: { ...item.diffs, [role]: diff(roleDiff("policy-" + id, " - policy-one\n")) } };
  }, async item => {
    approved.push([item.proposal.id, item.revision]);
    if (item.proposal.id === "two") throw new Error("Refused");
  }, { edited: new Set(), uncertain: new Set() });
  await runInOrder(reviewed.map(item => ({ id: item.proposal.id, item })), ({ item }) => approve(item), () => false,
    (id, result) => { results[id] = result; });
  assert.deepEqual(loaded, ["two", "three"], "only proposals sharing an edited file are loaded again");
  assert.deepEqual(approved, [["one", undefined], ["two", "fresh"], ["four", undefined]]);
  assert.deepEqual(results, {
    one: { ok: true }, two: { ok: false, error: "Refused" }, three: { ok: false, error: changedSinceReview }, four: { ok: true },
  });
});

test("a refused approval never lets later proposals use a newer revision", async () => {
  const approved = [];
  const results = [];
  const batch = { edited: new Set(), uncertain: new Set() };
  // Someone else edited the role after the review, so the service refuses every reviewed revision.
  const approve = reviewedApproval(async id => ({ ...detail(id), revision: "fresh" }), async item => {
    approved.push(item.revision);
    throw new Error("The role changed. Review it again in Studio.");
  }, batch);
  await runInOrder([detail("one"), detail("two")].map(item => ({ id: item.proposal.id, item })), ({ item }) => approve(item),
    () => false, (_, result) => results.push(result.ok));
  assert.deepEqual(approved, [undefined, undefined]);
  assert.deepEqual(results, [false, false]);
  assert.equal(batch.edited.size, 0);

  // A lost reply can hide an approval that was applied. A diff that moved is then held back.
  const moved = reviewedApproval(async id => ({ ...detail(id), diffs: { [role]: roleDiff("policy-" + id, " - policy-one\n") } }),
    async () => assert.fail("must not approve"), batch);
  await assert.rejects(moved(detail("two")), new RegExp(changedSinceReview));
});

test("stopping leaves the remaining proposals untouched", async () => {
  const seen = [];
  await runInOrder([{ id: "one" }, { id: "two" }], async ({ id }) => { seen.push(id); }, () => seen.length > 0, () => {});
  assert.deepEqual(seen, ["one"]);
});

test("the expected role warning matches the review service", async () => {
  const service = await readFile(new URL("../../packages/pipeline/src/pipeline/feedback_review.py", import.meta.url), "utf8");
  assert.ok(service.includes(roleChangedWarning));
});
