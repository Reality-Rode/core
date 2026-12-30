import type { AuthoringProposal } from "./api";
import type { TeamGroup } from "./teamMap";

type WorkflowProposal = Pick<AuthoringProposal, "target_id" | "status" | "manager_scope">;

export function workflowAssignment(
  proposal: WorkflowProposal,
  teams: TeamGroup[] | undefined,
  assignableTeamIds: readonly string[],
  organization: string,
  canManage: boolean,
) {
  const current = (teams ?? []).filter(team => team.workflow_ids.includes(proposal.target_id));
  const scope = proposal.manager_scope;
  const proposingTeam = teams?.find(team => team.id === scope?.team_id);
  const proposingTeamName = proposingTeam?.name || scope?.team_id;
  const sameOrganization = scope?.organization_id === organization;
  const afterApproval = proposal.status === "staged" && sameOrganization && scope?.assign_workflow === true && proposingTeamName
    ? [...current.filter(team => team.id !== scope.team_id).map(team => team.name), proposingTeamName]
    : current.map(team => team.name);
  const manualTeam = proposal.status === "promoted" && sameOrganization && canManage && current.length === 0 &&
    proposingTeam && assignableTeamIds.includes(proposingTeam.id) ? proposingTeam : undefined;

  return { current, proposingTeamName, afterApproval, manualTeam };
}
