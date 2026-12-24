export const NOW = new Date("2026-12-24T16:40:00Z");

export type Status = "healthy" | "degraded" | "failing";
export type SpanKind = "agent" | "model" | "tool" | "knowledge" | "handoff";
export type Cell = "pass" | "fail" | "unscored";
export type ScorerKey = "outcome" | "tool" | "knowledge" | "passk" | "cost";

export type DepNode = {
  id: string;
  name: string;
  kind: "ingress" | "agent" | "model" | "tool" | "mcp" | "knowledge";
  p95ms: number;
  errorRate: number;
};

export type Run = {
  id: string;
  age: string;
  verdict: "pass" | "fail";
  silent: boolean;
  durationMs: number;
  cost: number;
  deps: string[];
  title: string;
};

export type Agent = {
  id: string;
  name: string;
  framework: string;
  team: string;
  status: Status;
  verified: number;
  silent: number;
  silentCount: number;
  description: string;
  owner: string;
  budgetUsed: number;
  budgetCap: number;
  live?: { title: string; age: string };
  lastSummary: string;
  rules: string[];
  runs: Run[];
};

export type DiffLine = { kind: "ctx" | "add" | "del"; text: string };

export type Span = {
  id: string;
  name: string;
  kind: SpanKind;
  durationMs: number;
  status: "ok" | "error";
  tokens?: number;
  tool?: string;
  argsPreview?: string;
  ruleId?: string;
  cited?: boolean;
  input: string;
  output: string;
  costUsd?: number;
  latency?: { label: string; ms: number }[];
  diff?: DiffLine[];
  children?: Span[];
};

export type ScorerResult = {
  id: string;
  name: string;
  pass: boolean;
  note: string;
};

export type Trace = {
  id: string;
  agentId: string;
  title: string;
  age: string;
  durationMs: number;
  cost: number;
  selfReported: "success" | "fail";
  verified: "pass" | "fail";
  silent: boolean;
  scorers: ScorerResult[];
  spans: Span[];
  focusSpanId: string;
};

export type Proposal = {
  id: string;
  title: string;
  sourceFailure: string;
  age: string;
  docId: string;
};

export type Doc = {
  id: string;
  title: string;
  type: "Rule" | "Fact" | "Exception" | "SOP";
  owner: string;
  confidence: number;
  effective: string;
  lastReviewed: string;
  tags: string[];
  body: string;
  provenance: { label: string; traceId?: string }[];
  proposalId?: string;
};

export type KNode = {
  id: string;
  label: string;
  docId?: string;
  children?: KNode[];
};

export type EvalCase = {
  id: string;
  name: string;
  agentId: string;
  tags: string[];
  fault: string;
  cells: Record<ScorerKey, Cell>;
  traceId?: string;
};

export type SuiteMode = "current" | "green" | "cost";

export type Suite = {
  id: string;
  label: string;
  suite: string;
  knowledge: string;
  agent: string;
  sha: string;
  mode: SuiteMode;
};

export const SCORERS: { key: ScorerKey; label: string }[] = [
  { key: "outcome", label: "Outcome" },
  { key: "tool", label: "Tools" },
  { key: "knowledge", label: "Knowledge" },
  { key: "passk", label: "Pass@3" },
  { key: "cost", label: "Cost" },
];

export const GATE_LABEL: Record<ScorerKey, string> = {
  outcome: "Outcome match",
  tool: "Tool accuracy",
  knowledge: "Knowledge consultation",
  passk: "Pass@3",
  cost: "Cost within cap",
};

export function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp(n: number, lo = 0.55, hi = 0.99) {
  return Math.min(hi, Math.max(lo, n));
}

function round3(n: number) {
  return Math.round(n * 1000) / 1000;
}

export type FleetRow = {
  day: string;
  label: string;
  support: number;
  billing: number;
  platform: number;
};

function buildFleet(): FleetRow[] {
  const rand = mulberry32(20261224);
  const rows: FleetRow[] = [];
  const end = new Date(Date.UTC(2026, 11, 24));
  for (let i = 89; i >= 0; i--) {
    const d = new Date(end);
    d.setUTCDate(d.getUTCDate() - i);
    const t = (89 - i) / 89;
    const label = d.toLocaleDateString("en-GB", {
      day: "numeric",
      month: "short",
      timeZone: "UTC",
    });
    rows.push({
      day: d.toISOString().slice(0, 10),
      label,
      support: round3(clamp(0.9 + t * 0.03 + (rand() - 0.5) * 0.035)),
      billing: round3(clamp(0.86 - t * 0.07 + (rand() - 0.5) * 0.04, 0.62, 0.95)),
      platform: round3(clamp(0.93 + t * 0.015 + (rand() - 0.5) * 0.02, 0.8, 0.99)),
    });
  }
  return rows;
}

export const fleetSeries = buildFleet();

export function fleetFor(workspace: "production" | "staging", days: 7 | 30 | 90) {
  const slice = fleetSeries.slice(-days);
  if (workspace === "production") return slice;
  return slice.map((r) => ({
    ...r,
    support: round3(r.support + (1 - r.support) * 0.45),
    billing: round3(r.billing + (1 - r.billing) * 0.5),
    platform: round3(r.platform + (1 - r.platform) * 0.3),
  }));
}

function spark(seed: number, start: number, end: number, noise: number) {
  const rand = mulberry32(seed);
  const out: number[] = [];
  for (let i = 0; i < 30; i++) {
    const t = i / 29;
    out.push(round3(start + (end - start) * t + (rand() - 0.5) * noise));
  }
  return out;
}

export const sparks = {
  verified: spark(3, 0.88, 0.914, 0.02),
  silent: spark(4, 0.062, 0.048, 0.008),
  catch: spark(5, 0.61, 0.73, 0.03),
  cost: spark(6, 0.102, 0.084, 0.012),
  calibration: spark(7, 0.64, 0.81, 0.025),
};

export type Kpi = {
  id: string;
  label: string;
  value: string;
  delta: number;
  unit: string;
  goodWhenUp: boolean;
  href: string;
  spark: keyof typeof sparks;
};

export const kpis: Record<"production" | "staging", Kpi[]> = {
  production: [
    {
      id: "verified",
      label: "Verified success",
      value: "91.4%",
      delta: 1.2,
      unit: "pp",
      goodWhenUp: true,
      href: "/evals",
      spark: "verified",
    },
    {
      id: "silent",
      label: "Silent failure",
      value: "4.8%",
      delta: -0.6,
      unit: "pp",
      goodWhenUp: false,
      href: "/correlation",
      spark: "silent",
    },
    {
      id: "catch",
      label: "Retrospective catch",
      value: "73%",
      delta: 4.1,
      unit: "pp",
      goodWhenUp: true,
      href: "/correlation",
      spark: "catch",
    },
    {
      id: "cost",
      label: "Cost / verified success",
      value: "$0.084",
      delta: -0.011,
      unit: "",
      goodWhenUp: false,
      href: "/evals",
      spark: "cost",
    },
  ],
  staging: [
    {
      id: "verified",
      label: "Verified success",
      value: "96.1%",
      delta: 0.4,
      unit: "pp",
      goodWhenUp: true,
      href: "/evals",
      spark: "verified",
    },
    {
      id: "silent",
      label: "Silent failure",
      value: "1.9%",
      delta: -0.2,
      unit: "pp",
      goodWhenUp: false,
      href: "/correlation",
      spark: "silent",
    },
    {
      id: "catch",
      label: "Retrospective catch",
      value: "81%",
      delta: 1.0,
      unit: "pp",
      goodWhenUp: true,
      href: "/correlation",
      spark: "catch",
    },
    {
      id: "cost",
      label: "Cost / verified success",
      value: "$0.091",
      delta: 0.004,
      unit: "",
      goodWhenUp: false,
      href: "/evals",
      spark: "cost",
    },
  ],
};
