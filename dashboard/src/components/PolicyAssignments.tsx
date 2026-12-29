import { displayName, policyRoles, type TeamMap, type TeamRole } from "@/lib/teamMap";

function names(roles: TeamRole[]) {
  return roles.map(role => role.name || displayName(role.id)).join(", ");
}

export function PolicyAssignments({ map, id }: { map?: TeamMap; id: string }) {
  if (!map) return <p className="mt-2 text-xs text-muted">Role assignments unavailable.</p>;
  const { assigned, workflowOnly } = policyRoles(map, id);
  return <div className="mt-2 space-y-1 text-xs text-secondary">
    {assigned.length ? <p><strong>Required by</strong>{" · "}{names(assigned)}</p> :
      <p className="text-warn">{workflowOnly.length ? "No direct role assignments." : "Unattached policy. No role requires it."}</p>}
    {workflowOnly.length > 0 && <p><strong>Required in workflow steps only</strong>{" · "}{names(workflowOnly)}</p>}
  </div>;
}
