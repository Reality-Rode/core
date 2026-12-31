import { createContext, useContext } from "react";
import type { TeamMap, TeamGroup } from "./teamMap";
import type { NeedsYou } from "./needsYou";
import type { useWorkflowSnapshot } from "./useWorkflowSnapshot";

type TeamScope = {
  snapshot: ReturnType<typeof useWorkflowSnapshot>;
  groups: TeamGroup[];
  addTeam: (team: TeamGroup) => void;
  scopeQuery: string;
  map?: TeamMap;
  label: string;
  organizationId: string;
  organizationName: string;
  teamId?: string;
  preview: boolean;
  needs: NeedsYou;
};

export const TeamScopeContext = createContext<TeamScope | null>(null);

export function useTeamScope() {
  const scope = useContext(TeamScopeContext);
  if (!scope) throw new Error("Missing team selection");
  return scope;
}
