export type TeamRole = { id: string; responsibility: string; policies: string[]; forbidden: string[]; output: string };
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
  preview_only?: boolean;
  steps: TeamStep[];
  returns: Route[];
  communication?: Grant[] | null;
  recovery: string;
  completion: string;
  guidance: string;
  monitor: string;
};
export type TeamMap = { roles: TeamRole[]; policies: {id: string; summary: string}[]; workflows: TeamFlow[] };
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
  return id.replace(/^(role|policy)-/, "").split(/[-_]/).map(word =>
    ["qa", "ui", "api", "pr"].includes(word) ? word.toUpperCase() : word.charAt(0).toUpperCase() + word.slice(1)
  ).join(" ");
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
