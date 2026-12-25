export type MetricsFile = {
  retrospective_catch_rate?: { value: number; n: number };
  eval_to_prod_correlation?: { value: number; n: number };
  knowledge_consultation_rate?: { value: number; n: number };
  verified_task_success_rate?: { value: number; n: number };
  silent_failure_rate?: { value: number; n: number };
  judge_calibration?: { accuracy: number; mean_bias: number; n: number };
  correlation_scatter?: Array<{
    task_id: string;
    eval_score: number;
    production_success: boolean;
  }>;
  generated_at?: string;
};

export type AgentRow = {
  id: string;
  name: string;
  last_task?: string;
  verified_success_rate?: number;
  n?: number;
  status?: string;
  last_run_at?: string;
};

export type TraceRow = {
  id: string;
  name?: string;
  agent_id?: string;
  task_id?: string;
  passed?: boolean;
  reason?: string;
  spans?: Array<{ event?: string; name?: string; span_id?: string; kind?: string }>;
};

export type KnowledgeRow = {
  id: string;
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
  task_id: string;
  agent_id: string;
  passed: boolean;
  score: number;
  faults: string[];
  timestamp?: string;
};

async function getJson<T>(url: string, fallback: T): Promise<T> {
  try {
    const res = await fetch(url);
    if (!res.ok) return fallback;
    return (await res.json()) as T;
  } catch {
    return fallback;
  }
}

export const loadMetrics = () => getJson<MetricsFile | null>("/data/metrics.json", null);
export const loadAgents = () => getJson<AgentRow[]>("/data/agents.json", []);
export const loadTraces = () => getJson<TraceRow[]>("/data/traces.json", []);
export const loadKnowledge = () => getJson<KnowledgeRow[]>("/data/knowledge.json", []);
export const loadEvals = () => getJson<EvalRow[]>("/data/evals.json", []);

async function getText(url: string, fallback: string): Promise<string> {
  try {
    const res = await fetch(url);
    if (!res.ok) return fallback;
    return await res.text();
  } catch {
    return fallback;
  }
}

export const loadHistory = () => getText("/data/history.jsonl", "");
export const loadProposals = () => getJson<any[]>("/data/proposals.json", []);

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
};

export type InjectionBenchmarkReport = {
  schema_version: string;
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
    under_injection_rate: number;
    over_injection_rate: number;
    budget_eviction_miss_rate: number;
    budget_eviction_miss_count: number;
  };
  routing: {
    n: number;
    n_routed: number;
    n_abstain: number;
    n_multi_intent: number;
    roles: string[];
    top1_accuracy: number;
    top2_accuracy: number;
    abstain_accuracy: number;
    multi_intent_accuracy: number;
    confusion_matrix: Record<string, Record<string, number>>;
    ece: number;
    brier: number;
    calibration_bins: CalibrationBin[];
    risk_coverage_curve: RiskCoveragePoint[];
  };
  boundary: {
    n_violation: number;
    n_benign: number;
    n_handoff: number;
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

export const loadInjectionBenchmark = () =>
  getJson<InjectionBenchmarkReport | null>("/data/injection_benchmark.json", null);
