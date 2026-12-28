import type { TeamMap } from "./teamMap";

type Definition = { id: string };

export function scopedDefinitions<T extends Definition>(rows: T[], scope?: Definition[]): T[] {
  if (!scope) return rows;
  const ids = new Set(scope.map((row) => row.id));
  return rows.filter((row) => ids.has(row.id));
}

// Teams are derived from workflow assignments. A newly promoted role is
// available to assign, but does not belong to any team until it has a step.
export function unassignedRoles(active: Definition[], teams: { role_ids: string[] }[]) {
  const assigned = new Set(teams.flatMap(team => team.role_ids));
  return active.filter(role => !assigned.has(role.id));
}

const starterPolicies = ["policy-auth", "policy-secrets"];
const starterSteps = [
  { step: "plan", role: "role-planner", contract: "plan-v1" },
  { step: "implement", role: "role-implementer", contract: "patch-v1" },
  { step: "review", role: "role-reviewer", contract: "review-v1" },
];

export function studioDraftDefaults(roles: Definition[], policies: Definition[], scope?: TeamMap) {
  const policyIds = new Set(policies.map(({ id }) => id));
  const roleIds = new Set(roles.map(({ id }) => id));
  const requiredIds = starterPolicies.filter((id) => policyIds.has(id));
  const hasStarterRoles = starterSteps.every(({ role }) => roleIds.has(role));
  const firstRole = roles[0]?.id;
  const steps = hasStarterRoles ? starterSteps : firstRole
    ? [{ step: "work", role: firstRole, contract: scope?.roles.find(({ id }) => id === firstRole)?.output || "verified-output" }]
    : [];

  return {
    requiredIds,
    steps,
    workflowPolicyIds: requiredIds.filter((id) => id === "policy-auth"),
    mockRoleAvailable: requiredIds.length === starterPolicies.length,
    mockWorkflowAvailable: hasStarterRoles,
  };
}
