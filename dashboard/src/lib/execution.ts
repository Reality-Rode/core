import type { WorkflowSession } from "./api";
import type { TeamFlow } from "./teamMap";
import type { StateKey } from "./visualKinds";

export type ManagedAttempt = {
  step_id: string;
  role_id: string;
  attempt: number;
  revision: number;
  status: string;
  predecessor_submission_ids: string[];
  submission_id: string | null;
  rejected_submission_id: string | null;
  supersedes_submission_id: string | null;
  provider_method: string;
  usage_status: "available" | "unavailable";
  project_sources?: { path: string; revision: string; sha256: string; lines?: string }[];
};

export type ManagedRun = {
  run_id: string;
  workflow_id: string;
  organization_id?: string | null;
  team_id?: string | null;
  revision: number;
  status: string;
  active_step_id: string | null;
  pause_reason: string | null;
  steps: { step_id: string; role_id: string; status: "done" | "current" | "pending" }[];
  pending_checks: string[];
  attempts: ManagedAttempt[];
  message_counts?: {from: string; to: string; kind: string; count: number}[] | null;
};

export function activeManagedStep(run: ManagedRun) {
  return run.steps.find(step => step.step_id === run.active_step_id && step.status === "current");
}

export function liveManagedRun(run?: ManagedRun) {
  return run?.status === "running" || run?.status === "ready" || run?.status === "paused";
}

export function managedMessageTotal(run: ManagedRun) {
  return run.message_counts?.reduce((sum, row) => sum + row.count, 0);
}

type ExecutionStatus = { state: StateKey; label: string };
type ExecutionStep = ExecutionStatus & { attempts: ManagedAttempt[] };

export type Execution = ExecutionStatus & {
  key: string;
  id: string;
  source: "session" | "managed";
  current?: string;
  steps: Record<string, ExecutionStep>;
  session?: WorkflowSession;
  run?: ManagedRun;
};

export function selectedExecution(options: Execution[], requested: string | null) {
  if (requested !== null) return options.find(item => item.key === requested);
  return options.find(item => item.run?.status === "running") ?? options.find(item => liveManagedRun(item.run));
}

export function runStatus(status: string): ExecutionStatus {
  switch (status) {
    case "ready": return { state: "wait", label: "Ready" };
    case "running": return { state: "active", label: "Running" };
    case "paused": return { state: "attention", label: "Paused" };
    case "cancelled": return { state: "neutral", label: "Cancelled" };
    case "completion_pending": return { state: "wait", label: "Completion pending" };
    case "complete": return { state: "pass", label: "Complete" };
    case "hook_failed": return { state: "fail", label: "Completion hook failed" };
    default: return { state: "unknown", label: "Status unavailable" };
  }
}

function managedStepStatus(
  step: ManagedRun["steps"][number],
  attempts: ManagedAttempt[],
  run: ManagedRun,
  current: string | undefined,
): ExecutionStatus {
  if (step.status === "done") return { state: "pass", label: "Accepted" };
  if (step.step_id === current) {
    if (run.status === "running") {
      const liveAttempts = attempts.filter(attempt => attempt.revision === run.revision);
      if (liveAttempts.some(attempt => attempt.status === "submitted") &&
          !liveAttempts.some(attempt => attempt.status === "running")) {
        return { state: "wait", label: "Submitted" };
      }
    }
    return runStatus(run.status);
  }
  if (step.status === "pending") {
    const lastAttempt = attempts.at(-1);
    if (lastAttempt?.status === "rejected") return { state: "fail", label: "Rejected" };
    if (lastAttempt?.status === "invalidated") return { state: "attention", label: "Invalidated" };
    return { state: "wait", label: "Pending" };
  }
  return { state: "unknown", label: "Status unavailable" };
}

function managedExecution(run: ManagedRun): Execution {
  const current = run.status !== "complete"
    ? activeManagedStep(run)?.step_id
    : undefined;
  const attemptsByStep = new Map(run.steps.map(step => [step.step_id, {
    role: step.role_id,
    attempts: [] as ManagedAttempt[],
  }]));
  for (const attempt of run.attempts ?? []) {
    const step = attemptsByStep.get(attempt?.step_id);
    if (step && step.role === attempt.role_id) step.attempts.push(attempt);
  }

  const steps = Object.fromEntries(run.steps.map(step => {
    const attempts = attemptsByStep.get(step.step_id)!.attempts;
    return [step.step_id, { ...managedStepStatus(step, attempts, run, current), attempts }];
  }));
  return { ...runStatus(run.status), key: "managed:" + run.run_id, id: run.run_id,
    source: "managed", current, steps, run };
}

function sessionExecution(flow: TeamFlow, session: WorkflowSession): Execution {
  // Legacy exports reconstruct all steps from today's definition. Only the session's own
  // position and completion flag are evidence. Never infer other steps from the catalog.
  const positioned = session.steps.filter(step => step.status === "current");
  const currentStep = positioned.length === 1 ? positioned[0] : undefined;
  const current = !session.cancelled && !session.completed && currentStep && currentStep.index === session.step
    && currentStep.role_id === session.role_id ? flow.steps[currentStep.index]?.id : undefined;
  const steps: Execution["steps"] = Object.create(null);
  if (current) steps[current] = { state: "active", label: "Current", attempts: [] };
  const status = session.cancelled || session.completed || current ? sessionStatus(session)
    : { state: "unknown" as const, label: "Position unavailable" };
  return { ...status, key: "session:" + session.session_id, id: session.session_id,
    source: "session", current, steps, session };
}

export function sessionStatus(session: Pick<WorkflowSession, "cancelled" | "completed">): ExecutionStatus {
  if (session.cancelled) return { state: "neutral", label: "Cancelled" };
  if (session.completed) return { state: "pass", label: "Complete" };
  return { state: "active", label: "In progress" };
}

function hasId(id: unknown): id is string {
  return typeof id === "string" && id.trim().length > 0;
}

export function executions(flow: TeamFlow, sessions: WorkflowSession[], runs: ManagedRun[]): Execution[] {
  if (flow.preview_only || !flow.steps.length ||
      flow.steps.some(step => !hasId(step.id) || !hasId(step.role)) ||
      new Set(flow.steps.map(step => step.id)).size !== flow.steps.length) return [];
  const matches = (record: ManagedRun | WorkflowSession) =>
    record?.workflow_id === flow.id && Array.isArray(record.steps) && record.steps.length === flow.steps.length;
  const projected = new Map<string, Execution>();

  for (const run of runs) {
    if (!matches(run) || !hasId(run.run_id) || projected.has("managed:" + run.run_id) ||
        !flow.steps.every(({id, role}, index) => {
          const step = run.steps[index];
          return step?.step_id === id && step.role_id === role;
        })) continue;
    const execution = managedExecution(run);
    projected.set(execution.key, execution);
  }

  for (const session of sessions) {
    if (session.ambiguous_scope) continue;
    if (!matches(session) || !hasId(session.session_id) || projected.has("session:" + session.session_id) ||
        !flow.steps.every(({role}, index) => {
          const step = session.steps[index];
          return step?.index === index && step.role_id === role;
        })) continue;
    const execution = sessionExecution(flow, session);
    if (!session.cancelled && !session.completed && !execution.current) continue;
    projected.set(execution.key, execution);
  }

  return [...projected.values()];
}
