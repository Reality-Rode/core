import type { SessionControl } from "./api";

export function visibleSessionControls(sessions: SessionControl[], teamId?: string, workflowId?: string | null) {
  return sessions.filter(session => (!teamId || session.team_id === teamId) &&
    (!workflowId || session.workflow_id === workflowId));
}

export function selectedSessionControl(sessions: SessionControl[], selectedReference?: string,
  requestedReference?: string | null) {
  const reference = selectedReference ?? requestedReference;
  if (reference) return sessions.find(session => session.reference === reference);
}
