export type TeamRole = { id: string; responsibility: string; policies: string[]; forbidden: string[]; output: string };
export type TeamStep = { id: string; role: string; checks: string[]; policies: string[]; output: string; attempts: number | null };
export type TeamFlow = { id: string; steps: TeamStep[]; returns: {from: string; to: string}[]; recovery: string; completion: string; guidance: string; monitor: string };
export type TeamMap = { roles: TeamRole[]; policies: {id: string; summary: string}[]; workflows: TeamFlow[] };
export type MapProps = { team: TeamMap; flow: TeamFlow; selected: string; onSelect: (roleId: string) => void; onSwitch: (role?: string) => void };


export function displayName(id: string) {
  return id.replace(/^(role|policy)-/, "").split(/[-_]/).map(word =>
    ["qa", "ui", "api", "pr"].includes(word) ? word.toUpperCase() : word.charAt(0).toUpperCase() + word.slice(1)
  ).join(" ");
}
