import { savedName } from "./displayNames.ts";

export type TeamRole = { id: string; name?: string; responsibility: string; policies: string[]; forbidden: string[]; output: string };
export type TeamStep = { id: string; role: string; checks: string[]; policies: string[]; output: string; attempts: number | null };
export type Route = { from: string; to: string };
export type Grant = Route & { kinds: string[]; max_rounds: number; max_body_bytes: number };
export type MessageCount = Route & {kind: string; count: number};

// Index actual traffic independently of today's permissions. A recorded message never creates a grant.
export function messageCounts(rows: MessageCount[] | null | undefined, kind = "") {
  if (!Array.isArray(rows)) return undefined;
  const totals = new Map<string, Map<string, number>>();
  for (const row of rows) {
    if ((kind && row.kind !== kind) || !Number.isSafeInteger(row.count) || row.count < 1) continue;
    const sent = totals.get(row.from) ?? new Map<string, number>();
    sent.set(row.to, (sent.get(row.to) ?? 0) + row.count);
    totals.set(row.from, sent);
  }
  return (from: string, to: string) => totals.get(from)?.get(to) ?? 0;
}
export type TeamFlow = {
  id: string;
  name?: string;
  source?: string;
  preview_only?: boolean;
  steps: TeamStep[];
  returns: Route[];
  communication?: Grant[] | null;
  recovery: string;
  completion: string;
  guidance: string;
  monitor: string;
};
export type TeamPolicy = { id: string; summary: string; name?: string; description?: string; tags?: string[] };
export type TeamMap = { roles: TeamRole[]; policies: TeamPolicy[]; workflows: TeamFlow[] };

export function policyRoles(map: TeamMap, id: string) {
  const steps = new Set(map.workflows.flatMap(flow =>
    flow.preview_only ? [] : flow.steps.filter(step => step.policies.includes(id)).map(step => step.role)));
  return {
    assigned: map.roles.filter(role => role.policies.includes(id)),
    workflowOnly: map.roles.filter(role => !role.policies.includes(id) && steps.has(role.id)),
  };
}
export type TeamGroup = { id: string; name: string; role_ids: string[]; workflow_ids: string[] };
export type MapProps = {
  execution?: import("./execution").Execution;
  following?: boolean;
  team: TeamMap;
  flow: TeamFlow;
  selected: string;
  stepId?: string;
  onSelect: (role: string, step?: string) => void;
  onSwitch: (role?: string, step?: string) => void;
};

export function displayName(id: string) {
  const saved = savedName(id);
  if (saved) return saved;
  return id.replace(/^(role|policy)-/, "").split(/[-_]/).map(word =>
    ["qa", "ui", "api", "pr"].includes(word) ? word.toUpperCase() : word.charAt(0).toUpperCase() + word.slice(1)
  ).join(" ");
}

// Only collapse the two built-in delivery definitions after resolving membership.
// Old links and recorded executions can still request their exact version.
export function deliveryChoices<T extends {id: string}>(rows: T[], preferred?: string | null): T[] {
  const legacy = "feature-delivery";
  const managed = "feature-delivery-v2";
  if (!rows.some(row => row.id === legacy) || !rows.some(row => row.id === managed)) return rows;
  return rows.filter(row => row.id !== (preferred === managed ? legacy : managed));
}

export function deliveryMap(map: TeamMap, preferred?: string | null): TeamMap {
  const workflows = deliveryChoices(map.workflows, preferred);
  return workflows === map.workflows ? map : {...map, workflows};
}

export function guidedWorkflowPair(map: TeamMap | undefined, folderDefault?: string | null) {
  if (!folderDefault?.startsWith("workflow-")) return undefined;
  const session = map?.workflows.find(flow => flow.id === folderDefault &&
    flow.source === "guided-setup" && !flow.preview_only && flow.communication == null);
  const managed = map?.workflows.find(flow => flow.id === `${folderDefault}-v2` &&
    flow.source === "guided-setup" && !flow.preview_only && Array.isArray(flow.communication));
  return session && managed ? { session, managed } : undefined;
}

export function groupMap(map: TeamMap, group: TeamGroup): TeamMap {
  const roles = map.roles.filter(role => group.role_ids.includes(role.id));
  const known = new Set(roles.map(role => role.id));
  const workflows = map.workflows.filter(flow =>
    group.workflow_ids.includes(flow.id) && flow.steps.every(step => known.has(step.role)));
  const policyIds = new Set([
    ...roles.flatMap(role => role.policies),
    ...workflows.flatMap(flow => flow.steps.flatMap(step => step.policies)),
  ]);
  return { roles, workflows, policies: map.policies.filter(policy => policyIds.has(policy.id)) };
}

// Key permissions by step. The same role can participate at different points with different grants.
export function channels(flow: TeamFlow, kind = "") {
  const byStep = new Map(flow.steps.map(step => [step.id, new Map<string, Grant>()]));
  for (const grant of flow.communication ?? []) {
    if (grant.from === grant.to || !byStep.has(grant.to) || !grant.kinds.length) continue;
    if (!kind || grant.kinds.includes(kind)) byStep.get(grant.from)?.set(grant.to, grant);
  }
  return byStep;
}

export function stepName(flow: TeamFlow, step: TeamStep) {
  const name = displayName(step.role);
  return flow.steps.some(other => other !== step && other.role === step.role)
    ? name + " · " + displayName(step.id) : name;
}
export function channelPairs(flow: TeamFlow, links: ReturnType<typeof channels>) {
  const steps = new Map(flow.steps.map(step => [step.id, step]));
  const pairs = [];
  for (const [source, outgoing] of links) {
    for (const [target, forward] of outgoing) {
      const reverse = links.get(target)?.get(source);
      if (reverse && source > target) continue;
      pairs.push({from: steps.get(source)!, to: steps.get(target)!, forward, reverse});
    }
  }
  return pairs;
}

// The URL identifies the selection. Only IDs found in this organization's
// current snapshot can resolve to a team or starter.
export function teamSelectionFromQuery(
  query: URLSearchParams, maps: Record<string, TeamMap>, groups: TeamGroup[],
  starters: ReadonlyArray<{id: string; name: string}>,
) {
  const example = query.get("example") ?? query.get("team");
  const group = query.get("group");
  if (example) {
    const starter = starters.find(entry => entry.id === example);
    return {scopeQuery: new URLSearchParams({example}).toString(), preview: true,
      label: starter?.name ?? "Unavailable starter", map: starter && maps[starter.id] ? deliveryMap(maps[starter.id], "feature-delivery-v2") : undefined};
  }
  if (group) {
    const team = groups.find(entry => entry.id === group);
    return {scopeQuery: new URLSearchParams({group}).toString(), preview: false,
      label: team?.name ?? "Unavailable team", teamId: team?.id,
      map: team && maps.current ? groupMap(maps.current, team) : undefined};
  }
  return {scopeQuery: "", preview: false, label: "All teams", map: undefined};
}

/** Role requirements plus the additional rules on each of its workflow steps. */
export function rolePolicies(role: TeamRole, workflows: TeamFlow[]) {
  const required = new Set(role.policies);
  for (const flow of workflows) {
    for (const step of flow.steps) {
      if (step.role === role.id) for (const policy of step.policies) required.add(policy);
    }
  }
  return [...required];
}

// A shared workflow does not establish which team owned a run.
// Historical sessions without a team stay in the organization-wide history.
export function matchesTeamRun(row: {workflow_id: string; team_id?: string | null}, group: string | null, preview: boolean) {
  return !preview && (!group || row.team_id === group);
}

type ActivityScope = {
  organizationId: string;
  groupId: string | null;
  groups: TeamGroup[];
  preview: boolean;
};

type ActivityRecord = { ambiguous_scope?: boolean; workflow_id: string; team_id?: string | null; organization_id?: string | null };

export function scopedActivity<T extends ActivityRecord>(rows: T[], scope: ActivityScope, workflowId?: string | null) {
  const { organizationId, groupId, groups, preview } = scope;
  if (preview || (groupId && !groups.some(group => group.id === groupId))) return [];
  return rows.filter(row => (!row.ambiguous_scope || (!groupId && !workflowId))
    && matchesTeamRun(row, groupId, false)
    && (row.organization_id == null || row.organization_id === organizationId)
    && (!workflowId || row.workflow_id === workflowId));
}

export function activityWorkflowIds(map: TeamMap | undefined, rows: ActivityRecord[]) {
  return [...new Set([
    ...(map?.workflows.filter(flow => !flow.preview_only).map(flow => flow.id) ?? []),
    ...rows.filter(row => !row.ambiguous_scope).map(row => row.workflow_id),
  ])].sort();
}

export function scopedTraceRows<T extends { source?: string; session_id?: string | null }>(
  rows: T[], sessions: (ActivityRecord & { session_id: string })[], scope: ActivityScope, workflowId: string | null,
) {
  if (scope.preview) return [];
  if (!scope.groupId && !workflowId) return rows;
  const counts = new Map<string, number>();
  for (const { session_id } of sessions) counts.set(session_id, (counts.get(session_id) ?? 0) + 1);
  const scopedIds = new Set(scopedActivity(sessions, scope, workflowId)
    .filter(session => counts.get(session.session_id) === 1).map(session => session.session_id));
  return rows.filter(row => row.source === "live_session" && row.session_id && scopedIds.has(row.session_id));
}
