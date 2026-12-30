import type { RunControl } from "./api";

export function visibleRunControls(runs: RunControl[], teamId?: string, workflowId?: string | null) {
  return runs.filter(run => (!teamId || run.team_id === teamId) && (!workflowId || run.workflow_id === workflowId));
}

export function selectedRunControl(
  runs: RunControl[], requestedId: string | null, retainedId: string | undefined, suggestedId: string | undefined,
) {
  if (requestedId) return runs.find(run => run.run_id === requestedId);
  return runs.find(run => run.run_id === retainedId) ?? runs.find(run => run.run_id === suggestedId) ??
    runs.find(run => run.can_cancel) ?? runs[0];
}

export function canPromoteProposal(runs: RunControl[] | null, checking: boolean, sessionBlockers = 0) {
  return !checking && runs !== null && runs.length === 0 && sessionBlockers === 0;
}

// Keep copied commands safe to paste into PowerShell or a POSIX shell and
// reject identifiers that could be interpreted as flags or prompt instructions.
const commandId = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$/;

export function runRecoveryPrompt(organization: string, run: RunControl) {
  const reference = run.reference ?? run.run_id;
  if (!commandId.test(organization) || !commandId.test(reference)) return null;
  const org = `'${organization}'`;
  const id = `'${reference}'`;
  if (run.can_restart) {
    const team = run.team_id ? "" : " If team selection is required, confirm the team with me before retrying with --team.";
    return `Start a fresh RealityRode run from this cancelled run. Use the installed RealityRode workspace environment and run:\n\npython -B -m pipeline.run_restart --org ${org} --run-id ${id}\n\nReport the new run ID and the next step.${team}`;
  }
  // An uncertain dispatch can still require reconciliation after revocation.
  if ((run.revoked && run.health !== "attention") || run.health === "ended") return null;
  const inspect = run.reference ? `pipeline.run_restart --inspect --org ${org} --run-id ${id}`
    : `pipeline.session_hook workflow recovery --org ${org} --run ${id}`;
  return `Help me recover this RealityRode run. Use the installed RealityRode workspace environment and inspect the run with\n\npython -B -m ${inspect}\n\nUse the recovery plan to explain the current state and the next allowed action.`;
}
