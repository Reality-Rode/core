import type { TeamMap } from "./teamMap";

export const starters = [
  {
    id: "base-software-dev",
    name: "Engineering",
    description: "Plan, implement, test and review software changes.",
  },
  {
    id: "game-dev-studio",
    name: "Game Dev Studio",
    description: "Coordinate game design, gameplay, UI, playtesting and release review.",
  },
] as const;

export const organizationTemplates = [{
  id: "empty",
  name: "Start from scratch",
  description: "Begin with zero roles, policies and workflows.",
}, ...starters] as const;

export type StarterId = typeof organizationTemplates[number]["id"];

const reservedId = /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/;

export function validSetupId(id: string) {
  return /^[a-z0-9][a-z0-9-]*$/.test(id) && !reservedId.test(id);
}

export function suggestSetupId(name: string, organization = false) {
  const id = name.normalize("NFKD").toLowerCase().replace(/\p{Mark}/gu, "")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return id && (reservedId.test(id) || (organization && id === "default"))
    ? id + (organization ? "-org" : "-team") : id;
}

export function teamWorkflowOptions(map: TeamMap | undefined) {
  if (!map) return [];
  const activeRoles = new Set(map.roles.map(role => role.id));
  return map.workflows.filter(workflow => !workflow.preview_only && workflow.steps.length > 0 &&
    workflow.steps.every(step => activeRoles.has(step.role)));
}

export function teamSelection(map: TeamMap | undefined, checkedIds: string[]) {
  const workflows = teamWorkflowOptions(map).filter(flow => checkedIds.includes(flow.id));
  const roleIds = [...new Set(workflows.flatMap(flow => flow.steps.map(step => step.role)))];
  const roles = map?.roles.filter(role => roleIds.includes(role.id)) ?? [];
  const policyIds = [...new Set([
    ...roles.flatMap(role => role.policies),
    ...workflows.flatMap(flow => flow.steps.flatMap(step => step.policies ?? [])),
  ])].sort();
  return { workflowIds: workflows.map(flow => flow.id), roleIds, policyIds };
}
