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

export type WorkflowDraftResult = {
  artifact_markdown: string;
  draft: WorkflowDraft;
  roles: string[];
  policies: string[];
};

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
