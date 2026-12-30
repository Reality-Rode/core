import { metadataDraft, metadataUpdate } from "../src/lib/policyMetadata.ts";
import { explorerView } from "../src/lib/studioCatalog.ts";
import test from "node:test";
import assert from "node:assert/strict";
import { matchesTeamRun, deliveryChoices, messageCounts, channels, channelPairs, groupMap, guidedWorkflowPair, stepName, policyRoles, rolePolicies, scopedActivity, scopedTraceRows, teamSelectionFromQuery } from "../src/lib/teamMap.ts";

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

test("team selection follows the organization and does not borrow live roles for starter previews", () => {
  const a = {id: "alice", policies: ["studio"]};
  const b = {id: "bob", policies: ["build"]};
  const workflows = [{id:"play", steps:[{role:"alice", policies:["review"]}]}];
  const current = {roles:[a,b], policies:["studio","review","build"].map(id=>({id})), workflows};
  const example = {roles:[a], policies:[{id:"studio"}], workflows};
  const teams = [{id:"build", name:"Build", role_ids:["alice"], workflow_ids:["play"]}];
  const starters = [{id:"build", name:"Starter"}];
  const select = q => teamSelectionFromQuery(new URLSearchParams(q), {current,build:example}, teams, starters);
  assert.deepEqual(select("group=build").map.roles, [a]);
  assert.deepEqual(select("group=build").map.policies.map(p=>p.id), ["studio","review"]);
  assert.equal(select("group=build").preview, false);
  assert.equal(select("team=build").map, example);
  assert.equal(select("example=build").map, example);
  assert.equal(select("group=missing").map, undefined);
  assert.equal(select("group=missing").scopeQuery, "group=missing");
  assert.equal(select("").scopeQuery, "");
});

test("an empty selected team remains scoped and does not fall back to organization workflows", () => {
  const current = { roles: [{ id: "outside" }], policies: [], workflows: [{ id: "outside-flow", steps: [] }] };
  const empty = { id: "empty", name: "Empty", role_ids: [], workflow_ids: [] };
  const selected = teamSelectionFromQuery(new URLSearchParams("group=empty"), { current }, [empty], []);
  assert.equal(selected.scopeQuery, "group=empty");
  assert.equal(selected.teamId, "empty");
  assert.deepEqual(selected.map, { roles: [], workflows: [], policies: [] });
});

test("role detail combines role and workflow rules only for the current participant", () => {
  const role = {id: "writer", policies: ["shared"]};
  const flows = [{steps: [{role: "writer", policies: ["verify", "shared"]}, {role: "reader", policies: ["other"]}]}];
  assert.deepEqual(rolePolicies(role, flows), ["shared", "verify"]);
  assert.deepEqual(role.policies, ["shared"]);
});

test("a policy reports every role requiring it through role or workflow configuration", () => {
  const roles = [
    { id: "writer", policies: ["shared"] },
    { id: "reader", policies: [] },
    { id: "reviewer", policies: ["different-policy"] },
  ];
  const map = { roles, workflows: [
    { steps: [{ role: "reader", policies: ["shared"] }, { role: "writer", policies: ["shared"] }] },
    { preview_only: true, steps: [{ role: "reader", policies: ["unattached"] }] },
  ] };
  assert.deepEqual(policyRoles(map, "shared"), { assigned: [roles[0]], workflowOnly: [roles[1]] });
  assert.deepEqual(policyRoles(map, "different-policy"), { assigned: [roles[2]], workflowOnly: [] });
  assert.deepEqual(policyRoles(map, "unattached"), { assigned: [], workflowOnly: [] });
});

test("one delivery choice follows the installed default and keeps version-specific teams", () => {
  const legacy = {id: "feature-delivery"};
  const v2 = {id: "feature-delivery-v2"};
  const other = {id: "custom-v2"};
  const rows = [legacy, v2, other];
  assert.deepEqual(deliveryChoices(rows), [legacy, other]);
  assert.deepEqual(deliveryChoices(rows, v2.id), [v2, other]);
  assert.deepEqual(deliveryChoices([v2, other]), [v2, other]);
  assert.deepEqual(deliveryChoices([legacy], v2.id), [legacy]);
  assert.equal(rows.length, 3);
});

test("shared workflows do not mix team run histories", () => {
  const run = {workflow_id: "build", team_id: "first"};
  assert.equal(matchesTeamRun(run, "first", false), true);
  assert.equal(matchesTeamRun(run, "second", false), false);
  assert.equal(matchesTeamRun(run, null, true), false);
  assert.equal(matchesTeamRun({workflow_id: "build"}, "first", false), false);
  assert.equal(matchesTeamRun({workflow_id: "build"}, null, false), true);
});

test("activity history matches persisted organization, team and workflow even for historical definitions", () => {
  const current = { run_id: "current", organization_id: "org", team_id: "first", workflow_id: "build" };
  const historic = { ...current, run_id: "historic", workflow_id: "retired" };
  const rows = [current, historic, { ...current, team_id: "second" },
    { ...current, organization_id: "another-org" }, { ...current, team_id: null }];
  const scope = { organizationId: "org", groupId: "first", groups: [{ id: "first" }], preview: false };
  assert.deepEqual(scopedActivity(rows, scope), [current, historic]);
  assert.deepEqual(scopedActivity(rows, scope, "build"), [current]);
  assert.deepEqual(scopedActivity(rows, scope, "retired"), [historic]);
  assert.deepEqual(scopedActivity(rows, { ...scope, groups: [] }), []);
  assert.deepEqual(scopedActivity(rows, { ...scope, preview: true }), []);
});

test("team and workflow filtered trace views require a unique live session with recorded scope", () => {
  const scope = { organizationId: "org", groupId: "first", groups: [{ id: "first" }], preview: false };
  const member = { session_id: "owned", team_id: "first", workflow_id: "build" };
  const sessions = [member, { ...member, session_id: "duplicate" },
    { ...member, session_id: "duplicate", team_id: "second" },
    { ...member, session_id: "unassigned", team_id: undefined }];
  const ambiguous = { ...member, ambiguous_scope: true };
  assert.deepEqual(scopedActivity([ambiguous], scope), []);
  assert.deepEqual(scopedActivity([ambiguous], { ...scope, groupId: null }, "build"), []);
  assert.deepEqual(scopedActivity([ambiguous], { ...scope, groupId: null }), [ambiguous]);
  const trace = { id: "visible", source: "live_session", session_id: "owned" };
  const rows = [trace, { ...trace, id: "ambiguous", session_id: "duplicate" },
    { ...trace, id: "no-team", session_id: "unassigned" }, { ...trace, id: "eval", source: "injector_eval" },
    { ...trace, id: "missing", session_id: null }];
  assert.deepEqual(scopedTraceRows(rows, sessions, scope, "build"), [trace]);
  assert.deepEqual(scopedTraceRows(rows, sessions, scope, "review"), []);
  assert.deepEqual(scopedTraceRows(rows, sessions.map(s => ({ ...s, ambiguous_scope: true })), scope, "build"), []);
  assert.deepEqual(scopedTraceRows(rows, sessions, { ...scope, groupId: null }, null), rows);
});

test("guided workflow maps distinguish the folder default from its managed permissions", () => {
  const session = { id: "workflow-garden", source: "guided-setup", steps };
  const managed = { id: "workflow-garden-v2", source: "guided-setup", steps, communication: [] };
  const map = { workflows: [session, managed, flow] };
  assert.deepEqual(guidedWorkflowPair(map, session.id), { session, managed });
  assert.equal(guidedWorkflowPair({ workflows: [{ ...session, source: undefined }, managed] }, session.id), undefined);
  assert.equal(guidedWorkflowPair({ workflows: [session, { ...managed, source: "studio" }] }, session.id), undefined);
  assert.equal(guidedWorkflowPair(map, managed.id), undefined);
  assert.equal(guidedWorkflowPair({ workflows: [session, { ...managed, preview_only: true }] }, session.id), undefined);
  assert.equal(guidedWorkflowPair({ workflows: [managed] }, session.id), undefined);
  assert.equal(guidedWorkflowPair({ workflows: [session, { ...managed, communication: undefined }] }, session.id), undefined);
});

test("guided projects show the managed map by default while preserving explicit views", () => {
  const view = (query, guided = true) => explorerView(new URLSearchParams(query), guided);
  assert.equal(view(""), "flow");
  assert.equal(view("", false), "team");
  assert.equal(view("view=team"), "team");
  assert.equal(view("view=flow"), "flow");
  assert.equal(view("view=runs"), "runs");
  assert.equal(view("run=managed-run&view=team"), "runs");
  assert.equal(view("session=folder-chat&view=flow"), "runs");
});

test("a bulk title edit leaves legacy tags and descriptions untouched", () => {
  const original = { title: "Old", description: " Original ", tags: ["QA Review", "QA"] };
  const draft = metadataDraft(original);
  assert.equal(metadataUpdate("p", original, draft), null);
  assert.deepEqual(metadataUpdate("p", original, { ...draft, title: "New" }), { id: "p", title: "New" });
  assert.deepEqual(metadataUpdate("p", original, { ...draft, tags: "qa, qa, regression" }),
    { id: "p", tags: ["qa", "regression"] });
});
