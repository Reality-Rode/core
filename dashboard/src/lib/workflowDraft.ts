export type WorkflowStep = {
  step_id: string;
  role_id: string;
  required_policy_ids: string[];
  exclusive_paths: string[];
  output_contract: string;
  required_checks: string[];
  attempt_limit: number;
  workers?: unknown[];
};

export type WorkflowEdge = {
  from_step_id: string;
  to_step_id: string;
  kinds: string[];
  max_rounds: number;
  max_body_bytes: number;
};

export type WorkflowDraft = {
  steps: WorkflowStep[];
  communication: { default: "deny"; edges: WorkflowEdge[] };
  budgets: {
    max_corrective_retries_per_edge: number;
    max_rejection_events: number;
    max_transport_retries: number;
  };
};

export type WorkflowMode = "session" | "managed";
export type SessionWorkflowDraft = { steps: string[] };
export type WorkflowDraftResult = {
  artifact_markdown: string;
  roles: string[];
  policies: string[];
  /** Roles in the list above that are still proposals. */
  proposed_roles?: string[];
} & ({ mode: "session"; draft: SessionWorkflowDraft; fixed_order?: boolean } | { mode?: "managed"; draft: WorkflowDraft });

export const workflowModes = {
  session: { label: "Local session", description: "Select roles in order. Start from a local chat or CLI with RealityRode admission configured." },
  managed: { label: "Managed workflow", description: "Configure handoffs, checks and retries. Starting a run requires managed workflow setup and an authorized operator." },
} satisfies Record<WorkflowMode, { label: string; description: string }>;

export function checkedWorkflowMode(workflow?: { legacy: boolean }): WorkflowMode | undefined {
  if (typeof workflow?.legacy === "boolean") return workflow.legacy ? "session" : "managed";
}

export function workflowModeError(expected: WorkflowMode | undefined, workflow?: { legacy: boolean }): string | undefined {
  const actual = checkedWorkflowMode(workflow);
  if (expected && actual !== expected) {
    return `The preview must validate a ${workflowModes[expected].label.toLowerCase()} to match the selected execution mode.`;
  }
}

export function sessionWorkflowErrors(draft: SessionWorkflowDraft, roles: string[]): string[] {
  if (!draft.steps.length) return ["Add at least one role to the session order."];
  return draft.steps.flatMap((role, index) => roles.includes(role) ? [] : [`Step ${index + 1}: choose an active role.`]);
}

const positiveInteger = (value: number) => Number.isSafeInteger(value) && value > 0;
const retryLimits = [
  ["max_corrective_retries_per_edge", "Corrective retries"],
  ["max_rejection_events", "Total rejections"],
  ["max_transport_retries", "Transport retries"],
] as const;

export function managedWorkflowErrors(draft: WorkflowDraft, roles: string[], policies: string[]): string[] {
  const errors: string[] = [];
  if (!draft.steps.length) errors.push("Add at least one handoff step.");
  for (const [index, step] of draft.steps.entries()) {
    const fields = [];
    if (!roles.includes(step.role_id)) fields.push("an active role");
    if (!step.output_contract.trim()) fields.push("an output contract");
    if (!positiveInteger(step.attempt_limit)) fields.push("a positive whole number of attempts");
    if (step.required_policy_ids.some(policy => !policies.includes(policy))) fields.push("available policies");
    if (fields.length) errors.push(`Step ${index + 1}: enter ${fields.join(", ")}.`);
  }
  for (const edge of draft.communication.edges) {
    if (!edge.kinds.length || !positiveInteger(edge.max_rounds) || !positiveInteger(edge.max_body_bytes)) {
      errors.push(`${edge.from_step_id} → ${edge.to_step_id}: select message types and enter positive whole numbers for rounds and bytes, or remove the grant.`);
    }
  }
  for (const [key, label] of retryLimits) {
    if (!Number.isSafeInteger(draft.budgets[key]) || draft.budgets[key] < 0) {
      errors.push(`${label}: enter zero or a positive whole number.`);
    }
  }
  return errors;
}

export function summarizeSessionEdits(before: SessionWorkflowDraft, after: SessionWorkflowDraft): string[] {
  if (JSON.stringify(before.steps) === JSON.stringify(after.steps)) return [];
  return ["Session order · " + after.steps.join(" → ")];
}

// Compare by step ID and direction. The same person may own several steps.
export function summarizeEdits(before: WorkflowDraft, after: WorkflowDraft): string[] {
  const details: string[] = [];
  const differs = (a: unknown, b: unknown) => JSON.stringify(a) !== JSON.stringify(b);
  const previous = new Map(before.steps.map(step => [step.step_id, step]));
  const next = new Map(after.steps.map(step => [step.step_id, step]));
  if (differs([...previous.keys()], [...next.keys()])) {
    details.push("Handoffs · " + [...next.keys()].join(" → "));
  }
  for (const step of after.steps) {
    const old = previous.get(step.step_id);
    if (!old) {
      details.push(`Added ${step.step_id} · ${step.role_id}`);
      continue;
    }
    const fields = [
      ["role_id", "role"], ["attempt_limit", "attempts"], ["output_contract", "output"],
      ["required_policy_ids", "policies"], ["required_checks", "checks"], ["exclusive_paths", "paths"],
    ] as const;
    for (const [field, label] of fields) {
      if (differs(old[field], step[field])) {
        details.push(`${step.step_id} · ${label} · ${String(old[field]) || "none"} → ${String(step[field]) || "none"}`);
      }
    }
  }
  for (const id of previous.keys()) if (!next.has(id)) details.push("Removed step · " + id);

  const routes = (draft: WorkflowDraft) => new Map(draft.communication.edges.map(edge =>
    [JSON.stringify([edge.from_step_id, edge.to_step_id]), edge]));
  const original = routes(before);
  const updated = routes(after);
  for (const key of new Set([...original.keys(), ...updated.keys()])) {
    const old = original.get(key);
    const edge = updated.get(key);
    if (!differs(old, edge)) continue;
    const route = (edge ?? old)!;
    const pair = route.from_step_id + " → " + route.to_step_id;
    const limits = (item: WorkflowEdge) => item.kinds.join(", ") + " · " + item.max_rounds + " rounds · " + item.max_body_bytes + " bytes";
    if (!edge) details.push("Revoked · " + pair);
    else if (!old) details.push("Granted · " + pair + " · " + limits(edge));
    else details.push(pair + " · " + limits(old) + " → " + limits(edge));
  }
  for (const key of Object.keys(after.budgets) as (keyof WorkflowDraft["budgets"])[]) {
    if (before.budgets[key] !== after.budgets[key]) {
      details.push(`${key.replaceAll("_", " ")} · ${before.budgets[key] ?? "unset"} → ${after.budgets[key]}`);
    }
  }
  return details;
}
