export type ProjectPlan = {
  team_name: string;
  workflow: { id: string; name: string; steps: string[]; channels: ProjectChannel[] };
  roles: { id: string; name: string; instructions: string; output_contract: string; required_ids: string[]; tags: string[]; allowed_tags: string[] }[];
  policies: { id: string; name: string; body: string; tags: string[] }[];
};

export type ProjectChannel = {
  from_step_id: string;
  to_step_id: string;
  kinds: ("question" | "answer" | "feedback")[];
};

// A generation result retained before the managed workflow rollout must be regenerated for review.
export function hasManagedPlanReview(plan: ProjectPlan) {
  return Array.isArray(plan?.workflow?.channels) && Array.isArray(plan.roles) && Array.isArray(plan.policies) &&
    plan.roles.every(role => Array.isArray(role?.tags) && Array.isArray(role?.allowed_tags)) &&
    plan.policies.every(policy => Array.isArray(policy?.tags));
}

export function projectPath(parent: string, id: string) {
  const base = parent.trim();
  if (!/^(?:[A-Za-z]:[\\/]|\/(?!\/))/.test(base) || /[\r\n\0]/.test(base) ||
      base.split(/[\\/]/).some(part => part === ".." || part.toLowerCase() === ".git") ||
      !/^[a-z0-9][a-z0-9-]*$/.test(id)) return "";
  return childFolder(base, id);
}

export function childFolder(base: string, id: string) {
  const separator = base.includes("\\") ? "\\" : "/";
  return base.replace(/[\\/]+$/, "") + separator + id;
}

// Keep the folder, organization and application state out of model requests.
export function planRequest(description: string, model: string) {
  return { description: description.trim(), model };
}

export function wizardError(err: unknown) {
  const message = err instanceof Error ? err.message : "";
  if (message === "REFUSE_RESULT") return "The model returned a team with missing or invalid details. Try generating it again.";
  if (message === "REFUSE_REQUEST") return "Check the project description and remove any sensitive details before trying again.";
  if (message === "REFUSE_JOB_EXPIRED") return "The saved team request expired. Generate again to start a fresh request.";
  if (message === "REFUSE_JOB_OFFLINE") return "Studio lost contact with the team request. Use the same description and model to reconnect.";
  if (message === "REFUSE_MODEL" || message === "REFUSE_MODEL_CHANGED" || message === "REFUSE_PROVIDER") {
    return "Check the saved model and live probe in the Default organization’s Studio.";
  }
  if (message.startsWith("REFUSE_")) return "Studio could not finish the request. Check the connection and try again.";
  return message || "Setup could not finish. Your choices are still here.";
}
