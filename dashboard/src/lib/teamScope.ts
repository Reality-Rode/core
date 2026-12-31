import { createContext, useContext, useMemo } from "react";
import { setSavedNames } from "./displayNames";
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
  names: object;
};

/** Load saved titles into the shared name lookup before any page renders with them. */
export function useCatalogNames(current?: TeamMap, preview?: TeamMap) {
  return useMemo(() => {
    const names = [current, preview].flatMap(map => map ? [...map.roles, ...map.policies, ...map.workflows] : []);
    setSavedNames(names);
    return names;
  }, [current, preview]);
}

/** Pages with their own data use this to show new titles once the catalog arrives. */
export function useSavedNames() {
  return useTeamScope().names;
}

export const TeamScopeContext = createContext<TeamScope | null>(null);

export function useTeamScope() {
  const scope = useContext(TeamScopeContext);
  if (!scope) throw new Error("Missing team selection");
  return scope;
}
