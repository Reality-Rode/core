export type TypeFamily = "blue" | "violet" | "plum" | "azure" | "indigo" | "graphite";
export type KindSpec = { label: string; icon: string; family: TypeFamily };
export type StateKey = "pass" | "fail" | "attention" | "active" | "wait" | "unknown" | "neutral";
export type StateSpec = { label: string; icon: string; key: StateKey };

export const kindSpec = {
  role: { label: "Role", icon: "UserRound", family: "blue" },
  agent: { label: "Agent", icon: "Bot", family: "blue" },
  policy: { label: "Policy", icon: "Gavel", family: "violet" },
  note: { label: "Note", icon: "NotebookText", family: "violet" },
  fact: { label: "Fact", icon: "BookOpen", family: "violet" },
  workflow: { label: "Workflow", icon: "GitBranch", family: "plum" },
  run: { label: "Run", icon: "Activity", family: "plum" },
  handoff: { label: "Handoff", icon: "ArrowRightLeft", family: "plum" },
  step: { label: "Step", icon: "ListTree", family: "plum" },
  proposal: { label: "Proposal", icon: "FilePenLine", family: "plum" },
  check: { label: "Check", icon: "ClipboardList", family: "azure" },
  benchmark: { label: "Benchmark", icon: "ListChecks", family: "azure" },
  experiment: { label: "Experiment", icon: "FlaskConical", family: "azure" },
  evidence: { label: "Evidence", icon: "BookMarked", family: "azure" },
  job: { label: "Job", icon: "BriefcaseBusiness", family: "graphite" },
  approval: { label: "Approval", icon: "Stamp", family: "graphite" },
  cost: { label: "Cost", icon: "Wallet", family: "indigo" },
  receipt: { label: "Usage record", icon: "ReceiptText", family: "indigo" },
  usage: { label: "Usage", icon: "ChartColumn", family: "indigo" },
  system: { label: "System", icon: "Cog", family: "graphite" },
  model: { label: "Model", icon: "Cpu", family: "graphite" },
  tool: { label: "Tool", icon: "Wrench", family: "graphite" },
  organization: { label: "Organization", icon: "Building2", family: "graphite" },
  session: { label: "Session", icon: "Layers", family: "plum" },
  other: { label: "Other", icon: "FileText", family: "graphite" },
} as const satisfies Record<string, KindSpec>;

export type RecordKind = keyof typeof kindSpec;

export const stateSpec: Record<StateKey, StateSpec> = {
  pass: { key: "pass", label: "Passed", icon: "CircleCheck" },
  fail: { key: "fail", label: "Failed", icon: "CircleX" },
  attention: { key: "attention", label: "Needs attention", icon: "TriangleAlert" },
  active: { key: "active", label: "In progress", icon: "CircleDot" },
  wait: { key: "wait", label: "Pending", icon: "Clock3" },
  unknown: { key: "unknown", label: "Unknown", icon: "CircleHelp" },
  neutral: { key: "neutral", label: "No data", icon: "CircleMinus" },
};

const statusStates: Record<string, StateKey> = {
  pass: "pass", passed: "pass", accepted: "pass", approved: "pass", promoted: "pass", done: "pass", complete: "pass", completed: "pass", verified: "pass",
  fail: "fail", failed: "fail", rejected: "fail", reverted: "fail", error: "fail",
  attention: "attention", "needs attention": "attention", warning: "attention", blocked: "attention",
  active: "active", current: "active", running: "active", "in progress": "active", "in-progress": "active", started: "active",
  staged: "wait", discarded: "neutral",
  pending: "wait", waiting: "wait", queued: "wait", "approval pending": "wait", draft: "wait", paused: "wait", unpriced: "wait",
  "no-live-run": "neutral", "no live activity": "neutral", empty: "neutral", none: "neutral", unavailable: "neutral", "no data": "neutral",
};

const statusLabels: Record<string, string> = {
  staged: "Staged", discarded: "Discarded",
  current: "Current", draft: "Draft", paused: "Paused", unpriced: "Unpriced", "no-live-run": "No live activity",
  "no live activity": "No live activity", "approval pending": "Approval pending", queued: "Queued", running: "Running",
  verified: "Verified", promoted: "Promoted", accepted: "Accepted", approved: "Approved", rejected: "Rejected", reverted: "Reverted",
};

export function stateFor(status?: string | null): StateSpec {
  const normalized = (status ?? "").trim().toLowerCase();
  if (!normalized) return stateSpec.neutral;
  const key = Object.hasOwn(statusStates, normalized) ? statusStates[normalized] : undefined;
  if (!key) return stateSpec.unknown;
  const knownLabel = Object.hasOwn(statusLabels, normalized) ? statusLabels[normalized] : undefined;
  return knownLabel ? { ...stateSpec[key], label: knownLabel } : stateSpec[key];
}
