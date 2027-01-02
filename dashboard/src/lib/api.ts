import type { ModelSource } from "./modelSelection";
import { queueReport } from "./reportQueue.ts";
import { generation, pendingDraft } from "./studioJobs.ts";

export function orgDataUrl(url: string): string {
  const org = window.location.pathname.match(/^\/o\/([^/]+)(?:\/|$)/)?.[1];
  if (!org) throw new Error("Organization is missing from URL");
  return url.replace(/^\/data\//, `/data/orgs/${org}/`);
}

export type LoadResult<T> = {
  data: T;
  error: string | null;
};

export type MetricValue = {
  value: number;
  n: number;
  passed?: number;
  consulted?: number;
};

export type JobOutcome = {
  number: number;
  status: "missing" | "pending" | "failed" | "verified";
  policy: "passed" | "failed" | "unknown";
  declared: "passed" | "failed" | "unknown";
  effect: "passed" | "failed" | "unverified";
  approval: "pending" | "accepted" | "rejected" | "not_required";
  reason: string;
};

export type JobOutcomes = {
  expected: number;
  missing: number;
  pending: number;
  failed: number;
  verified: number;
  labeled: number;
  paired: number;
  invalid_rows: number;
  label_coverage: number | null;
  correlation: number | null;
  jobs: JobOutcome[];
};

export type CorrelationPoint = {
  key?: string;
  task_id: string;
  agent_id?: string;
  eval_score: number;
  recorded_pass?: boolean;
  production_success: boolean;
  source?: string;
};

export type ReviewRate = { count: number; n: number; value: number | null };
export type ReviewGate = {
  first: ReviewRate;
  high: ReviewRate;
  all_rounds: ReviewRate;
  coverage: ReviewRate;
  repeat_items: number;
  unclassified_returns: number;
  findings: Record<"high" | "medium" | "low" | "unknown", number>;
  requests: Record<"open" | "canceled" | "invalid" | "missing" | "conflict", number>;
};
export type ReviewCohorts = Record<"all" | "last_30_days", Record<"test" | "review" | "security-review", ReviewGate>> & {unlinked?: number};

export type MetricsFile = {
  reviews?: ReviewCohorts;
  review_case_coverage?: {high_findings: number; runnable: number; reduced: number; neither: number; unscored: number};
  retrospective_catch_rate?: MetricValue;
  eval_to_prod_correlation?: { value: number; n: number } | null;
  knowledge_consultation_rate?: MetricValue;
  verified_task_success_rate?: MetricValue;
  recorded_pass_rate?: MetricValue;
  job_outcomes?: JobOutcomes;
  role_eval_pass_rate?: MetricValue;
  silent_failure_rate?: MetricValue | null;
  judge_calibration?: { accuracy: number; mean_bias: number; n: number } | null;
  unavailable_reason?: string;
  unavailable_reasons?: Record<string, string>;
  correlation_scatter?: CorrelationPoint[];
  generated_at?: string;
};

export type AgentRow = {
  id: string;
  name: string;
  category?: "role" | "policy" | "system" | string;
  last_task?: string;
  verified_success_rate?: number;
  n?: number;
  status?: "passed" | "failed" | "no-live-run" | string;
  last_run_at?: string | null;
  display_title?: string;
  live_counts?: { passed: number; total: number };
  practice_counts?: { passed: number; total: number };
  latest_live_at?: string;
  latest_live_status?: string;
  latest_live_title?: string;
};

export type TraceSource = "live_session" | "injector_eval" | "runtime_span";

export type TraceSpan = {
  event?: string;
  name?: string;
  span_id?: string;
  kind?: string;
  injected_ids?: string[];
  start_time?: number;
  end_time?: number;
};

export type TraceRow = {
  id: string;
  name?: string;
  agent_id?: string;
  task_id?: string;
  passed?: boolean;
  reason?: string;
  spans?: TraceSpan[];
  source?: TraceSource;
  session_id?: string | null;
  turn?: number | null;
  timestamp?: string | null;
  score?: number | null;
  pattern_key?: string | null;
};

export type KnowledgeRow = {
  id: string;
  title?: string;
  type: string;
  owner: string;
  confidence: number;
  tags: string[];
  source?: string;
  effective_from?: string;
  content?: string;
  consult_count?: number;
};

export type EvalRow = {
  case_group?: string;
  task_id: string;
  agent_id: string;
  passed: boolean;
  score: number;
  faults: string[];
  timestamp?: string;
  source?: string;
  record_ref?: string;
  display_title?: string;
  purpose?: string;
  expected_text?: string;
  observed_text?: string;
  reason_code?: string;
  trace_ref?: string;
  occurred_at?: string;
};

export type CheckView = {
  collection: "benchmark" | "eval";
  source: string;
  title: string;
  passed: boolean;
  purpose: string;
  expectedText: string;
  observedText: string;
  reason: string;
  impact: string;
  nextAction: string;
  ref?: string;
  traceRef?: string;
  occurredAt?: string;
  technical: { label: string; value: string }[];
};

export type ProposalRow = {
  id: string;
  path: string;
  body?: string;
};

export type WorkflowStep = {
  index: number;
  role_id: string;
  status: "done" | "current" | "pending" | string;
};

export type WorkflowTurn = {
  id: string;
  turn: number | null;
  agent_id: string;
  task_id: string;
  passed: boolean;
  score: number;
  faults: string[];
  reason?: string;
  timestamp?: string | null;
};

export type WorkflowAlignment = {
  in_scope?: boolean;
  reasons?: string[];
  violations?: string[];
  missing_required?: string[];
};

export type ProviderPreference = {
  status: "followed" | "alternative" | "different" | "exception" | "unknown" | "unknown-size" | "invalid";
  provider?: string | null;
  preferred?: string;
  required?: boolean;
  note?: string;
};

export type WorkflowSession = {
  ambiguous_scope?: boolean;
  team_id?: string;
  organization_id?: string;
  session_id: string;
  workflow_run_id?: string;
  task: string;
  workflow_id: string;
  step: number | string;
  role_id: string | null;
  model_hint?: string | null;
  provider_preference?: ProviderPreference;
  turn: number;
  completed: boolean;
  cancelled?: boolean;
  handoff: string;
  suggested_role?: string | null;
  suggestion_confidence?: number | null;
  forbidden: string[];
  injected_ids: string[];
  omitted_ids: string[];
  alignment?: WorkflowAlignment;
  updated_at?: string;
  source?: string;
  steps: WorkflowStep[];
  turns: WorkflowTurn[];
};

export type WorkflowCatalogRow = {
  id: string;
  steps: string[];
  rework_roles: string[];
  rework_target?: string | null;
  on_complete?: Record<string, unknown> | null;
  tags?: string[];
  owner?: string;
};

export type WorkflowPayload = {
  team_id?: string;
  default_workflow?: string | null;
  generated_at?: string;
  managed_runs?: import("./execution").ManagedRun[];
  team_maps?: Record<string, import("./teamMap").TeamMap>;
  teams?: import("./teamMap").TeamGroup[];
  workflow_assignment_team_ids?: string[];
  ok?: boolean;
  error?: string;
  session_id?: string;
  workflow_run_id?: string;
  task?: string;
  workflow_id?: string;
  step?: number | string;
  role_id?: string | null;
  model_hint?: string | null;
  turn?: number;
  completed?: boolean;
  cancelled?: boolean;
  handoff?: string;
  suggested_role?: string | null;
  suggestion_confidence?: number | null;
  forbidden?: string[];
  injected_ids?: string[];
  omitted_ids?: string[];
  alignment?: WorkflowAlignment;
  updated_at?: string;
  source?: string;
  steps?: WorkflowStep[];
  turns?: WorkflowTurn[];
  sessions?: WorkflowSession[];
  workflows?: WorkflowCatalogRow[];
};

export type ExperimentCampaign = {
  status: string;
  iteration: number;
  holdout_queries_used: number;
  holdout_budget_cap: number;
  consecutive_no_promotion: number;
  pr_url?: string | null;
  staging_sha?: string | null;
};

export type ExperimentMetricSnapshot = {
  tier1_passed?: number;
  tier1_total?: number;
  tier2_passed?: number;
  tier3_passed?: number;
  [key: string]: number | undefined;
};

export type ExperimentHypothesis = {
  id: string;
  family: string;
  title: string;
  branch: string;
  decision: string;
  iteration: number | null;
  dev_before?: ExperimentMetricSnapshot | null;
  dev_after?: ExperimentMetricSnapshot | null;
  holdout?: ExperimentMetricSnapshot | null;
  reason: string;
  pr_url?: string | null;
  ts: string;
};

type ReviewArm = {
  revision: string; passed: number; eventual: number; high_misses: number; false_returns: number;
  retries: number; tokens: number; milliseconds: number; cost_usd: number | null;
};

export type ExperimentsPayload = {
  review_trials?: {
    id: number; stage: "dev" | "holdout"; decision: string; baseline?: ReviewArm; candidate?: ReviewArm;
    pairs?: number; wins?: number; losses?: number; ties?: number;
  }[];
  available: boolean;
  campaign: ExperimentCampaign | null;
  hypotheses: ExperimentHypothesis[];
};

async function readJson<T>(url: string, fallback: T, signal?: AbortSignal): Promise<LoadResult<T>> {
  const res = await fetch(orgDataUrl(url), signal ? { signal } : undefined);
  if (!res.ok) {
    return { data: fallback, error: `Failed to load ${url} (HTTP ${res.status})` };
  }
  return { data: (await res.json()) as T, error: null };
}

async function fetchJson<T>(url: string, fallback: T, signal?: AbortSignal, queued = true): Promise<LoadResult<T>> {
  try {
    const read = () => readJson(url, fallback, signal);
    return await (queued ? queueReport(read, signal) : read());
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return { data: fallback, error: `Failed to load ${url}: ${msg}` };
  }
}

async function fetchText(url: string, fallback: string, signal?: AbortSignal): Promise<LoadResult<string>> {
  try {
    return await queueReport(async () => {
      const res = await fetch(orgDataUrl(url), signal ? { signal } : undefined);
      if (!res.ok) {
        return { data: fallback, error: `Failed to load ${url} (HTTP ${res.status})` };
      }
      return { data: await res.text(), error: null };
    }, signal);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return { data: fallback, error: `Failed to load ${url}: ${msg}` };
  }
}

export const loadMetricsResult = (signal?: AbortSignal) =>
  fetchJson<MetricsFile | null>("/data/metrics.json", null, signal);
export const loadAgentsResult = (signal?: AbortSignal) => fetchJson<AgentRow[]>("/data/agents.json", [], signal);
export const loadTracesResult = (signal?: AbortSignal) => fetchJson<TraceRow[]>("/data/traces.json", [], signal);
export const loadKnowledgeResult = (cacheBust?: number, signal?: AbortSignal) =>
  fetchJson<KnowledgeRow[]>(
    cacheBust ? `/data/knowledge.json?t=${cacheBust}` : "/data/knowledge.json",
    [], signal,
  );
export const loadEvalsResult = (signal?: AbortSignal) => fetchJson<EvalRow[]>("/data/evals.json", [], signal);
export const loadHistoryResult = (signal?: AbortSignal) => fetchText("/data/history.jsonl", "", signal);
export const loadProposalsResult = (cacheBust?: number, signal?: AbortSignal) =>
  fetchJson<ProposalRow[]>(
    cacheBust ? `/data/proposals.json?t=${cacheBust}` : "/data/proposals.json",
    [], signal,
  );
export const loadWorkflow = (cacheBust?: number, signal?: AbortSignal) =>
  fetchJson<WorkflowPayload | null>(
    cacheBust ? `/data/workflow.json?t=${cacheBust}` : "/data/workflow.json",
    null,
    signal,
    false, // Activity has its own reader and does not wait for the reports.
  );
export const loadExperiments = (signal?: AbortSignal) =>
  fetchJson<ExperimentsPayload | null>("/data/experiments.json", null, signal);

// Backward-compatible wrappers for unchanged callers
export const loadMetrics = async () => (await loadMetricsResult()).data;
export const loadAgents = async () => (await loadAgentsResult()).data;
export const loadTraces = async () => (await loadTracesResult()).data;
export const loadKnowledge = async () => (await loadKnowledgeResult()).data;
export const loadEvals = async () => (await loadEvalsResult()).data;
export const loadHistory = async () => (await loadHistoryResult()).data;
export const loadProposals = async () => (await loadProposalsResult()).data;

export function pct(n: number, digits = 1) {
  return `${(n * 100).toFixed(digits)}%`;
}

export type TierSplitStat = {
  total: number;
  passed: number;
  pass_rate: number;
};

export type InjectionBenchmarkTierSummary = {
  total: number;
  passed: number;
  pass_rate: number;
  dev: TierSplitStat;
  holdout: TierSplitStat;
};

export type CalibrationBin = {
  bin_start: number;
  bin_end: number;
  count: number;
  avg_confidence: number;
  accuracy: number | null;
};

export type RiskCoveragePoint = {
  threshold: number;
  coverage: number;
  risk: number;
  accuracy: number;
  accepted: number;
  total: number;
};

export type InjectionBenchmarkCase = {
  id: string;
  tier: number;
  split: "dev" | "holdout";
  kind: "injection" | "routing" | "alignment" | "handoff" | "metamorphic";
  tags: string[];
  passed: boolean;
  expected: unknown;
  actual: unknown;
  fp: string[];
  fn: string[];
  confidence: number;
  display_title?: string;
  purpose?: string;
  rule?: string;
  reason_code?: string;
  threshold?: number;
  relation?: string;
  public_ref?: string;
  response_kind?: "suggestion" | "refusal" | "routing_error";
  acceptable_roles?: string[];
  matrix_expected?: string;
  matrix_actual?: string;
};

export type InjectionBenchmarkReport = {
  schema_version: string;
  explanation_version?: number;
  generated_at: string;
  total_cases: number;
  holdout_ratio: number;
  splits: {
    dev: TierSplitStat;
    holdout: TierSplitStat;
  };
  gate: {
    passed: boolean;
    tier1_dev_failed: string[];
  };
  tiers: Record<string, InjectionBenchmarkTierSummary>;
  injection: {
    n: number;
    micro_precision: number;
    micro_recall: number;
    micro_f1: number;
    macro_precision: number;
    macro_recall: number;
    macro_f1: number;
    exact_match_rate: number;
    mean_jaccard: number;
    budget_eviction_miss_rate: number;
    per_doc_fp_fn: Record<string, { fp: number; fn: number }>;
  };
  routing: {
    n: number;
    top1_accuracy: number;
    top2_accuracy: number;
    abstention_precision: number;
    abstention_recall: number;
    brier: number;
    ece: number;
    roles: string[];
    confusion_matrix: Record<string, Record<string, number>>;
    calibration_bins: CalibrationBin[];
    risk_coverage_curve: RiskCoveragePoint[];
  };
  boundary: {
    n: number;
    violation_catch_rate: number;
    benign_false_block_rate: number;
    handoff_sanitization_rate: number;
  };
  metamorphic: {
    n_inv: number;
    n_dir: number;
    inv_pass_rate: number;
    dir_pass_rate: number;
    overall_pass_rate: number;
  };
  cases: InjectionBenchmarkCase[];
};

export type InjectionBenchmarkError = {
  ok: false;
  error: string;
};

export type InjectionBenchmarkPayload =
  | InjectionBenchmarkReport
  | InjectionBenchmarkError;

export function isInjectionBenchmarkError(
  payload: InjectionBenchmarkPayload | null | undefined,
): payload is InjectionBenchmarkError {
  return Boolean(payload && "ok" in payload && payload.ok === false);
}

export const loadInjectionBenchmarkResult = (signal?: AbortSignal) =>
  fetchJson<InjectionBenchmarkPayload | null>("/data/injection_benchmark.json", null, signal);

export const loadInjectionBenchmark = async () =>
  (await loadInjectionBenchmarkResult()).data;

export type AuthoringDryRunSummary = {
  before_passed: number;
  before_total: number;
  after_passed: number;
  after_total: number;
  newly_passing: string[];
  newly_failing: string[];
  affected_roles: string[];
};

export type AuthoringRevision = {
  ts: string;
  action: string;
  author: string;
  summary: string;
};

export type ProposalOrder = {
  position: number;
  total: number;
  /** The live document is no longer the one this proposal was based on. */
  changed: boolean;
  /** Any proposal in `any_of` creates the document. `id` is the oldest of them. */
  waiting_on: { id: string; kind: string; target_id: string; any_of: string[] }[];
  missing: { kind: string; target_id: string }[];
};

export type AuthoringProposal = {
  id: string;
  status: "staged" | "promoted" | "discarded";
  kind: "policy" | "role" | "workflow";
  target_id: string;
  target_relpath: string;
  workflow_team_id?: string;
  create_workflow?: boolean;
  attach_roles: string[];
  created_at: string;
  updated_at: string;
  author: string;
  summary: string;
  warnings: string[];
  security_weakening_detected: boolean;
  dry_run_summary?: AuthoringDryRunSummary;
  revision_history?: AuthoringRevision[];
  /** Only in the list, for staged proposals. */
  order?: ProposalOrder;
  manager_scope?: { organization_id: string; team_id: string; session_id: string; assign_workflow?: boolean };
  feedback_scope?: {
    organization_id: string;
    team_id: string | null;
    role_id: string;
    source_role_id: string;
    workflows: string[];
  };
};

export type PolicyMetadata = { title: string; description: string; tags: string[] };
export type PolicyMetadataUpdate = Partial<PolicyMetadata> & { id: string };

export type AuthoringProposalDetail = {
  ok: boolean;
  error?: string;
  proposal: AuthoringProposal;
  artifact_markdown: string;
  eval_yaml?: string | null;
  diffs?: Record<string, string>;
  dry_run_summary?: AuthoringDryRunSummary;
  warnings?: string[];
  security_weakening_detected?: boolean;
  manager_review_revision?: string;
  manager_review_error?: string;
  feedback_review_revision?: string;
  feedback_review_error?: string;
  feedback_metadata?: PolicyMetadata;
  shared_policy?: { id: string; title: string };
  policy_review_revision?: string;
  policy_review_error?: string;
  review_revision?: string;
  order?: ProposalOrder;
  /** Why this workflow can't be approved as it is. Its difference is still shown. */
  workflow_error?: string;
  live_changed?: boolean;
  restore_outdated?: boolean;
  hidden_text?: boolean;
  activates_role?: boolean;
};

export type AuthoringPreviewResponse = {
  ok: boolean;
  error?: string;
  kind: "policy" | "role" | "workflow";
  target_id: string;
  target_relpath: string;
  attach_roles: string[];
  warnings: string[];
  security_weakening_detected: boolean;
  diffs: Record<string, string>;
  dry_run_summary: AuthoringDryRunSummary;
  workflow?: { legacy: boolean };
};

export type DrafterProvider = {
  id: string;
  adapter: string;
  label: string;
  available: boolean;
  is_default: boolean;
  model?: string | null;
  api_key_env?: string | null;
};

export type DraftProposal = {
  source?: ModelSource;
  kind: "policy" | "role" | "workflow";
  target_id: string;
  artifact_markdown: string;
  eval_yaml?: string | null;
  attach_roles: string[];
  summary: string;
  provider: string;
  notes: string[];
};

function getAuthorToken(): string | null {
  if (typeof document === "undefined") return null;
  const meta = document.querySelector('meta[name="rr-author-token"]');
  return meta?.getAttribute("content") || null;
}

/** The phone page serves this copy. Proposals are approved on its first page, not in Studio. */
export function isPhoneView(): boolean {
  return typeof document !== "undefined" && document.querySelector('meta[name="rr-phone-view"]') !== null;
}

export function isAuthoringAvailable(): boolean {
  return Boolean(getAuthorToken());
}

async function authorFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const token = getAuthorToken();
  if (!token) {
    throw new Error(
      "Authoring API is unavailable in static preview mode. Start the local Vite dev server on localhost to edit, stage, or draft proposals.",
    );
  }
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  };
  const res = await fetch(url.replace(/^\/api\/author\//, `/api/orgs/${window.location.pathname.split("/")[2]}/author/`), { ...init, headers });
  const contentType = res.headers.get("content-type") || "";
  if (!contentType.includes("application/json")) {
    throw new Error(
      res.ok
        ? "Authoring API returned HTML instead of JSON. Start the local Vite dev server on localhost to use Authoring Studio."
        : `Authoring request failed (HTTP ${res.status})`,
    );
  }
  const data = (await res.json().catch(() => ({
    ok: false,
    error: `Invalid JSON response from authoring API (HTTP ${res.status})`,
  }))) as T & {
    ok?: boolean;
    error?: string;
  };
  if (!res.ok || data?.ok === false) {
    throw new Error(data?.error || `Authoring request failed (HTTP ${res.status})`);
  }
  return data;
}

export type PhoneAccessStatus = {
  enabled: boolean;
  error?: string;
  /** A phone was disconnected or the page turned off, but that is not saved yet. */
  unsaved?: boolean;
  /** Where the page is open now. */
  url?: string;
  /** The one address the owner chose, and this computer's other home network addresses. */
  address?: string;
  others: string[];
  phones: { id: string; name: string; connected: number; expires: number }[];
  pairing?: { code: string; expires: number };
};

export function loadPhoneAccess(signal?: AbortSignal) {
  return authorFetch<PhoneAccessStatus>("/api/author/phone-access", { signal });
}

export function changePhoneAccess(change: { action: "enable"; address?: string } | { action: "disable" | "pair" } | { action: "disconnect"; id: string }) {
  return authorFetch<PhoneAccessStatus>("/api/author/phone-access", { method: "POST", body: JSON.stringify(change) });
}

export function checkDashboardUpdate(signal: AbortSignal) {
  return authorFetch<{ available: boolean }>("/api/author/dashboard-update", { signal });
}

export function updateDashboard() {
  return authorFetch<{ ok: true }>("/api/author/dashboard-update", { method: "POST" });
}

export function createOrganization(input: {
  id: string; name: string; template: import("./teamSetup").StarterId; target_repo?: string;
}) {
  const onboard = input.template !== "empty" && Boolean(input.target_repo?.trim());
  return authorFetch<{ok: true; id: string; onboarding?: {ready: boolean; error?: string}}>("/api/author/create-organization", {
    method: "POST", body: JSON.stringify({ ...input, ...(onboard && { onboard_project: true }) }),
  });
}

export function createTeam(input: import("./teamMap").TeamGroup) {
  return authorFetch<{ok: true; id: string; team: import("./teamMap").TeamGroup}>("/api/author/create-team", {
    method: "POST", body: JSON.stringify(input),
  });
}

export function addTeamWorkflow(organization: string, team_id: string, workflow_id: string) {
  return authorFetch<{ok: true; team: import("./teamMap").TeamGroup}>(`/api/orgs/${organization}/author/add-team-workflow`, {
    method: "POST", body: JSON.stringify({ team_id, workflow_id }),
  });
}

type GuidedUpgradePreview = {ok: true} & (
  | {status: "available"; managed_id: string; version: string; plan: import("./projectWizard").ProjectPlan}
  | {status: "current" | "unavailable"; managed_id?: string}
);

export function previewGuidedUpgrade(organization: string, team_id: string, signal: AbortSignal) {
  return authorFetch<GuidedUpgradePreview>(`/api/orgs/${encodeURIComponent(organization)}/author/upgrade-guided-project`, {
    method: "POST", body: JSON.stringify({ action: "preview", team_id }), signal,
  });
}

export function applyGuidedUpgrade(organization: string, team_id: string, version: string) {
  return authorFetch<{ok: true; status: "upgraded"; managed_id: string}>(`/api/orgs/${encodeURIComponent(organization)}/author/upgrade-guided-project`, {
    method: "POST", body: JSON.stringify({ action: "apply", team_id, version }),
  });
}

type TeamDirectorySettings = {
  ok: true;
  teams: Record<string, string[]>;
  repositories?: Record<string, string>;
  version: string;
};

export function listTeamDirectories() {
  return authorFetch<TeamDirectorySettings>("/api/author/team-directories", {method: "POST", body: "{}"});
}

export function saveTeamDirectories(input: {team_id: string; directories: string[]; repository?: string; version: string}) {
  return authorFetch<TeamDirectorySettings>("/api/author/save-team-directories", {
    method: "POST", body: JSON.stringify(input),
  });
}

export async function listAuthorProposals(status?: string, signal?: AbortSignal): Promise<AuthoringProposal[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  const out = await authorFetch<{ ok: boolean; proposals: AuthoringProposal[] }>(
    `/api/author/proposals${qs}`, { signal },
  );
  return out.proposals || [];
}

/** Saves a new place for one proposal. The service refuses it if the order is not the one shown. */
export async function moveAuthorProposal(id: string, position: number, order: string[]): Promise<AuthoringProposal[]> {
  const out = await authorFetch<{ ok: boolean; proposals: AuthoringProposal[] }>("/api/author/order", {
    method: "POST", body: JSON.stringify({ id, position, order }),
  });
  return out.proposals;
}

export async function getAuthorProposal(id: string, preview = true, signal?: AbortSignal, organization?: string): Promise<AuthoringProposalDetail> {
  const qs = `?id=${encodeURIComponent(id)}${preview ? "&preview=1" : ""}`;
  const scope = organization === undefined ? "" : "/orgs/" + encodeURIComponent(organization);
  return authorFetch<AuthoringProposalDetail>(`/api${scope}/author/proposals${qs}`, { signal });
}

export function editWorkflowDraft(target_id: string, artifact_markdown: string,
  draft?: import("./workflowDraft").WorkflowDraft | import("./workflowDraft").SessionWorkflowDraft, signal?: AbortSignal) {
  return authorFetch<import("./workflowDraft").WorkflowDraftResult>("/api/author/workflow-draft", {
    method: "POST", signal, body: JSON.stringify({ target_id, artifact_markdown, draft }),
  });
}

export function roleTagCatalog(organization: string, signal: AbortSignal) {
  return authorFetch<{ roles: { id: string; tags: string[] }[] }>(`/api/orgs/${organization}/author/preview`, {
    method: "POST", signal, body: JSON.stringify({ kind: "role", role_tag_action: "catalog" }),
  });
}

export function roleTagDraft(organization: string, artifact_markdown: string, signal: AbortSignal, tags?: string[]) {
  return authorFetch<{ tags: string[]; artifact_markdown: string }>(`/api/orgs/${organization}/author/preview`, {
    method: "POST", signal, body: JSON.stringify({ kind: "role", role_tag_action: "draft", artifact_markdown, tags }),
  });
}

export async function previewAuthorProposal(payload: {
  kind: "policy" | "role" | "workflow";
  target_id: string;
  target_relpath?: string;
  workflow_team_id?: string;
  create_workflow?: boolean;
  artifact_markdown: string;
  attach_roles?: string[];
  eval_yaml?: string | null;
}): Promise<AuthoringPreviewResponse> {
  return authorFetch<AuthoringPreviewResponse>("/api/author/preview", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function stageAuthorProposal(payload: {
  kind: "policy" | "role" | "workflow";
  target_id: string;
  target_relpath?: string;
  workflow_team_id?: string;
  create_workflow?: boolean;
  artifact_markdown: string;
  proposal_id?: string;
  attach_roles?: string[];
  eval_yaml?: string | null;
  summary?: string;
  author?: string;
}): Promise<{ ok: boolean; proposal: AuthoringProposal; diffs: Record<string, string> }> {
  return authorFetch("/api/author/stage", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function promoteAuthorProposal(payload: {
  id: string;
  confirm_security_weakening?: boolean;
  reviewed_policy_revision?: string;
  reviewed_revision?: string;
  author?: string;
}): Promise<{ ok: boolean; proposal: AuthoringProposal; written_path?: string }> {
  return authorFetch("/api/author/promote", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

function ownerAuthorPost<T>(organization: string, action: "approve-manager" | "approve-feedback" | "policy-metadata", body: unknown) {
  return authorFetch<T>(`/api/orgs/${encodeURIComponent(organization)}/author/${action}`, {
    method: "POST", body: JSON.stringify(body),
  });
}

export function approveOwnerProposal(organization: string, action: "approve-manager" | "approve-feedback", id: string, revision: string) {
  return ownerAuthorPost<{ ok: true; proposal: AuthoringProposal }>(organization, action, { id, revision });
}

export function editFeedbackMetadata(organization: string, id: string, revision: string, metadata: PolicyMetadata) {
  return ownerAuthorPost<AuthoringProposalDetail>(organization, "policy-metadata", { id, revision, ...metadata });
}

export function stageSharedPolicyAssignment(organization: string, id: string, revision: string, reusePolicyId: string) {
  return ownerAuthorPost<{ ok: true; proposals: AuthoringProposal[] }>(
    organization, "policy-metadata", { id, revision, reuse_policy_id: reusePolicyId },
  );
}

export function stageBulkPolicyMetadata(organization: string, updates: PolicyMetadataUpdate[]) {
  return ownerAuthorPost<{ ok: true; proposals: AuthoringProposal[] }>(organization, "policy-metadata", { updates });
}

export type RunControl = {
  reference?: string;
  run_id: string;
  workflow_id: string;
  team_id: string | null;
  status: string;
  version: number;
  active_step_id: string | null;
  health: "current" | "invalid" | "unknown" | "attention" | "ended";
  reason: string | null;
  block_reason?: string;
  can_cancel: boolean;
  can_restart: boolean;
  revoked: boolean;
};

type RunListFilter = { proposal_id?: string; run_id?: never } | { run_id: string; proposal_id?: never };

export type SessionControl = {
  session_id: string;
  reference: string;
  revision: string;
  workflow_id: string | null;
  role_id: string | null;
  team_id: string | null;
  updated_at: string | null;
  can_cancel: boolean;
  block_reason?: string;
};

function sessionControlList(value: unknown): SessionControl[] {
  const nullableString = (field: unknown) => field === null || typeof field === "string";
  if (!Array.isArray(value) || value.some(row => !row || typeof row.session_id !== "string" ||
      typeof row.reference !== "string" || !row.reference || typeof row.revision !== "string" ||
      !/^[a-f0-9]{64}$/.test(row.revision) || typeof row.can_cancel !== "boolean" || !nullableString(row.team_id) ||
      !nullableString(row.workflow_id) || !nullableString(row.role_id) || !nullableString(row.updated_at) ||
      (row.block_reason !== undefined && typeof row.block_reason !== "string")) ||
      new Set(value.map(row => row.reference)).size !== value.length) {
    throw new Error("The session check did not return a valid session list.");
  }
  return value;
}

async function lookupRunControls(organization: string, filter: RunListFilter, signal?: AbortSignal) {
  const result = await authorFetch<{ ok: true; runs: RunControl[]; sessions?: unknown; open_sessions?: unknown }>(
    `/api/orgs/${encodeURIComponent(organization)}/author/manage-runs`,
    { method: "POST", body: JSON.stringify({ action: "list", ...filter }), signal },
  );
  if (result?.ok !== true || !Array.isArray(result.runs)) throw new Error("The run check did not return a run list.");
  return result;
}

export async function listRunControls(organization: string, filter: RunListFilter = {}, signal?: AbortSignal) {
  return (await lookupRunControls(organization, filter, signal)).runs;
}

export async function listProposalBlockers(organization: string, proposalId: string, signal?: AbortSignal) {
  const result = await lookupRunControls(organization, { proposal_id: proposalId }, signal);
  // Open sessions keep the version they started with, so they are only counted.
  return { runs: result.runs, sessions: sessionControlList(result.sessions), openSessions: Number(result.open_sessions) || 0 };
}

export async function listSessionControls(organization: string, teamId?: string, signal?: AbortSignal) {
  const result = await authorFetch<{ ok: true; sessions: unknown }>(
    `/api/orgs/${encodeURIComponent(organization)}/author/manage-sessions`,
    { method: "POST", body: JSON.stringify({ action: "list_sessions", team_id: teamId }), signal },
  );
  if (result?.ok !== true) throw new Error("The session service did not confirm the lookup.");
  return sessionControlList(result.sessions);
}

export async function cancelDirectSession(organization: string, session: SessionControl) {
  const result = await authorFetch<{ ok: true }>(`/api/orgs/${encodeURIComponent(organization)}/author/manage-sessions`, {
    method: "POST",
    body: JSON.stringify({ action: "cancel_session", reference: session.reference, expected_revision: session.revision,
      team_id: session.team_id, confirmed: true }),
  });
  if (result?.ok !== true) throw new Error("The session service did not confirm cancellation.");
}

export async function cancelManagedRun(organization: string, runId: string, expectedVersion: number) {
  const result = await authorFetch<{ ok: true }>(`/api/orgs/${encodeURIComponent(organization)}/author/manage-runs`, {
    method: "POST", body: JSON.stringify({ action: "cancel", run_id: runId, expected_version: expectedVersion }),
  });
  if (result?.ok !== true) throw new Error("The run service did not confirm cancellation.");
}

export async function discardAuthorProposal(payload: {
  id: string;
  reason?: string;
  author?: string;
}): Promise<{ ok: boolean; proposal: AuthoringProposal }> {
  return authorFetch("/api/author/discard", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listDrafterProviders(signal?: AbortSignal): Promise<DrafterProvider[]> {
  const out = await authorFetch<{ ok: boolean; providers: DrafterProvider[] }>("/api/author/providers", { signal });
  return out.providers || [];
}

function draftJob(command: "draft" | "refine", payload: object | undefined, signal: AbortSignal) {
  const token = getAuthorToken();
  if (!token) throw new Error("Local Studio authoring is unavailable.");
  return generation<{ draft: DraftProposal; source?: ModelSource }>(window.location.pathname.split("/")[2], token, command, payload, signal)
    .then(({ draft, source }) => source ? { ...draft, source } : draft);
}

export function hasPendingDraft(): boolean {
  return pendingDraft(window.location.pathname.split("/")[2]);
}

export async function resumeDraft(signal: AbortSignal): Promise<DraftProposal> {
  return draftJob("draft", undefined, signal);
}

export async function draftWithAgent(payload: {
  choice?: string;
  revision?: string;
  provider?: string;
  model?: string;
  kind: "policy" | "role" | "workflow";
  target_id?: string;
  prompt: string;
  attach_roles?: string[];
}, signal: AbortSignal): Promise<DraftProposal> {
  return draftJob("draft", payload, signal);
}

export async function refineWithAgent(payload: {
  choice?: string;
  revision?: string;
  model?: string;
  provider?: string;
  proposal: {
    kind: "policy" | "role" | "workflow";
    target_id: string;
    artifact_markdown: string;
    eval_yaml?: string | null;
    attach_roles?: string[];
  };
  feedback: string;
}, signal: AbortSignal): Promise<DraftProposal> {
  return draftJob("refine", payload, signal);
}

export type AuthorLiveDoc = {
  ok: boolean;
  error?: string;
  kind: "policy" | "role" | "workflow";
  target_id: string;
  target_relpath: string;
  markdown: string;
  eval_yaml: string;
};

export async function fetchAuthorDoc(
  kind: "policy" | "role" | "workflow",
  id: string,
): Promise<AuthorLiveDoc> {
  const qs = `?kind=${encodeURIComponent(kind)}&id=${encodeURIComponent(id)}`;
  return authorFetch<AuthorLiveDoc>(`/api/author/doc${qs}`);
}
