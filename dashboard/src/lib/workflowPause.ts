const PAUSE_REASONS: Record<string, string> = {
  REFUSE_BUDGET: "Retry budget exhausted",
  REFUSE_FINDINGS_OPEN: "Open findings require verification",
  REFUSE_GUIDE_LIMIT: "Assignment Guide request limit reached",
  REFUSE_HOOK: "Completion hook failed",
  REFUSE_NO_PREDECESSOR: "No predecessor submission",
  REFUSE_NO_PROGRESS: "Repeated evidence without progress",
  REFUSE_POLICY: "Workflow policy revoked",
  REFUSE_TIMEOUT: "Assignment timed out",
  REFUSE_TRANSPORT: "Provider transport failed",
  cancelled: "Run cancelled",
};

const nextAction=(reason:string) => {
  switch(reason) {
    case "REFUSE_FINDINGS_OPEN": return "Verify open findings before continuing.";
    case "REFUSE_GUIDE_LIMIT": return "Resume from the Guide checkpoint if attempts remain.";
    case "REFUSE_BUDGET": return "Ask the workflow owner to review the retry limit.";
    case "REFUSE_NO_PREDECESSOR": return "Review the previous step and its submitted work.";
    case "REFUSE_POLICY": return "Ask the owner to review the workflow policy.";
    case "cancelled": return "This run has stopped.";
    default: return "Inspect the most recent attempt before deciding how to proceed.";
  }
};

export function workflowPause(reason: string) {
  const label = Object.hasOwn(PAUSE_REASONS, reason) ? PAUSE_REASONS[reason] : "Reason unavailable";
  return label + " · " + nextAction(reason);
}
