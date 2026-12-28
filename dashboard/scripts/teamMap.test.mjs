import test from "node:test";
import assert from "node:assert/strict";
import { messageCounts, channels, channelPairs, groupMap, stepName } from "../src/lib/teamMap.ts";

const steps = [
  { id: "plan", role: "role-planner", policies: ["brief"] },
  { id: "build", role: "role-engineer", policies: [] },
  { id: "check", role: "role-planner", policies: [] },
];
const grant = (from, to, kind = "question") =>
  ({ from, to, kinds: [kind], max_rounds: 2, max_body_bytes: 256 });
const flow = { id: "make", steps, communication: [
  grant("build", "plan"), grant("plan", "build", "answer"), grant("check", "build", "feedback"),
] };

test("arrows preserve direction, per-step permissions and filtered message types", () => {
  const pairs = channelPairs(flow, channels(flow));
  assert.equal(pairs.length, 2);
  assert.equal(pairs.filter(pair => pair.reverse).length, 1);
  assert.equal(pairs.find(pair => !pair.reverse).from.id, "check");
  for (const edge of flow.communication) {
    const [pair] = channelPairs(flow, channels(flow, edge.kinds[0]));
    assert.deepEqual(pair.forward, edge);
    assert.equal(pair.reverse, undefined);
  }
  assert.notEqual(stepName(flow, steps[0]), stepName(flow, steps[2]));
});

test("handoffs and rework alone never imply a messaging route", () => {
  for (const communication of [null, undefined, [], [grant("x", "plan"), grant("plan", "x"), grant("plan", "plan")]]) {
    const route = { steps, communication, returns: [{from: "check", to: "plan"}] };
    assert.deepEqual(channelPairs(route, channels(route)), []);
  }
});

test("seven fully connected steps have 42 matrix entries and 21 two-way links", () => {
  const steps = Array.from({length: 7}, (_, i) => ({id: String(i)}));
  const communication = steps.flatMap(a => steps.filter(b => a !== b).map(b => grant(a.id, b.id)));
  const links = channels({steps, communication});
  assert.equal([...links.values()].reduce((sum, row) => sum + row.size, 0), 42);
  const pairs = channelPairs({steps}, links);
  assert.equal(pairs.length, 21);
  assert.ok(pairs.every(pair => pair.reverse));
});

test("teams can share roles without including other roles, policies or partial workflows", () => {
  const roles = ["role-planner", "role-engineer", "role-reviewer"].map(id => ({id, policies: [id]}));
  const map = { roles, policies: [...roles, {id: "brief"}], workflows: [flow] };
  const group = ids => groupMap(map, {role_ids: ids, workflow_ids: ["make"]});
  const project = group(["role-planner", "role-engineer"]);
  assert.deepEqual(project.roles, roles.slice(0, 2));
  assert.deepEqual(project.workflows, [flow]);
  assert.deepEqual(project.policies.map(p => p.id), ["role-planner", "role-engineer", "brief"]);
  const review = group(["role-planner", "role-reviewer"]);
  assert.deepEqual(review.workflows, []);
  assert.deepEqual(review.policies.map(p => p.id), ["role-planner", "role-reviewer"]);
});

test("recorded counts respect type and direction, with missing data distinct from zero", () => {
  assert.equal(messageCounts(undefined), undefined);
  assert.equal(messageCounts([])("build", "plan"), 0);
  const rows = [
    {from: "plan", to: "build", kind: "question", count: 3},
    {from: "plan", to: "build", kind: "feedback", count: 2},
    {from: "build", to: "plan", kind: "answer", count: 1},
  ];
  assert.equal(messageCounts(rows)("plan", "build"), 5);
  assert.equal(messageCounts(rows, "question")("plan", "build"), 3);
  assert.equal(messageCounts(rows, "question")("build", "plan"), 0);
  assert.equal(messageCounts(rows)("build", "plan"), 1);
});
