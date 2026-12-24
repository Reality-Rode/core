import { agents } from "./agents";
import { mulberry32 } from "./core";
import type { Cell, EvalCase, ScorerKey, Suite, SuiteMode } from "./core";

export const evalCases: EvalCase[] = [
  {
    id: "c-in-window",
    name: "Partial refund inside window",
    agentId: "refund-resolver",
    tags: ["refunds"],
    fault: "none",
    traceId: "tr_aa11",
    cells: { outcome: "pass", tool: "pass", knowledge: "pass", passk: "pass", cost: "pass" },
  },
  {
    id: "c-past-window",
    name: "Partial refund past window",
    agentId: "refund-resolver",
    tags: ["refunds"],
    fault: "silent-success",
    traceId: "tr_9f2c1a",
    cells: { outcome: "fail", tool: "pass", knowledge: "fail", passk: "fail", cost: "pass" },
  },
  {
    id: "c-status",
    name: "Order status, delivered",
    agentId: "order-status",
    tags: ["orders"],
    fault: "none",
    traceId: "tr_18aa02",
    cells: { outcome: "pass", tool: "pass", knowledge: "pass", passk: "pass", cost: "pass" },
  },
  {
    id: "c-stripe",
    name: "Stripe timeout on payout",
    agentId: "billing-reconciler",
    tags: ["billing"],
    fault: "tool-error",
    traceId: "tr_77c0de",
    cells: { outcome: "pass", tool: "fail", knowledge: "pass", passk: "pass", cost: "pass" },
  },
  {
    id: "c-vip",
    name: "VIP handoff",
    agentId: "escalation-router",
    tags: ["escalation"],
    fault: "none",
    traceId: "tr_c31e90",
    cells: { outcome: "pass", tool: "pass", knowledge: "unscored", passk: "pass", cost: "pass" },
  },
  {
    id: "c-goodwill",
    name: "Goodwill over cap",
    agentId: "refund-resolver",
    tags: ["refunds"],
    fault: "policy",
    traceId: "tr_ab9011",
    cells: { outcome: "fail", tool: "pass", knowledge: "fail", passk: "pass", cost: "pass" },
  },
  {
    id: "c-chargeback",
    name: "Chargeback packet",
    agentId: "chargeback-drafter",
    tags: ["billing"],
    fault: "stale-rule",
    traceId: "tr_cb1",
    cells: { outcome: "pass", tool: "pass", knowledge: "pass", passk: "pass", cost: "fail" },
  },
  {
    id: "c-dunning",
    name: "Dunning on a paid invoice",
    agentId: "dunning-clerk",
    tags: ["billing"],
    fault: "none",
    traceId: "tr_d1",
    cells: { outcome: "pass", tool: "pass", knowledge: "pass", passk: "pass", cost: "pass" },
  },
];

export const evalSuites: Suite[] = [
  {
    id: "r4",
    label: "24 Dec 16:02",
    suite: "2.14.0",
    knowledge: "2026.12.18",
    agent: "fleet@1.9.3",
    sha: "a1c4e90",
    mode: "current",
  },
  {
    id: "r3",
    label: "23 Dec 16:01",
    suite: "2.13.2",
    knowledge: "2026.12.18",
    agent: "fleet@1.9.2",
    sha: "b90e11c",
    mode: "green",
  },
  {
    id: "r2",
    label: "22 Dec 09:14",
    suite: "2.13.2",
    knowledge: "2026.12.11",
    agent: "fleet@1.9.2",
    sha: "44de0aa",
    mode: "cost",
  },
];

export function cellsFor(mode: SuiteMode, item: EvalCase): Record<ScorerKey, Cell> {
  if (mode === "current") return item.cells;
  const next = { ...item.cells };
  (Object.keys(next) as ScorerKey[]).forEach((key) => {
    if (next[key] !== "unscored") next[key] = "pass";
  });
  if (mode === "cost" && item.tags.includes("billing")) next.cost = "fail";
  return next;
}

export function scorerRate(cases: EvalCase[], key: ScorerKey, mode: SuiteMode) {
  const cells = cases.map((item) => cellsFor(mode, item)[key]).filter((cell) => cell !== "unscored");
  if (!cells.length) return null;
  return cells.filter((cell) => cell === "pass").length / cells.length;
}

export function caseRuns(item: EvalCase, cell: Cell) {
  const rand = mulberry32(
    item.id.split("").reduce((sum, ch) => sum + ch.charCodeAt(0), 0) + (cell === "fail" ? 9 : 3),
  );
  return [0, 1, 2, 3].map((index) => {
    const pass =
      cell === "unscored" ? rand() > 0.45 : cell === "pass" ? rand() > 0.2 : rand() > 0.72;
    return {
      id: `${item.id}-${index + 1}`,
      pass,
      latencyMs: Math.round(480 + rand() * 2400),
      cost: Math.round((0.012 + rand() * 0.09) * 1000) / 1000,
      traceId: index === 0 ? item.traceId : undefined,
    };
  });
}

export const taskClasses = [
  { id: "order-status", name: "Order status", harness: 0.96, verified: 0.95 },
  { id: "address", name: "Address change", harness: 0.9, verified: 0.88 },
  { id: "cancel", name: "Subscription cancel", harness: 0.89, verified: 0.86 },
  { id: "vip", name: "VIP escalation", harness: 0.93, verified: 0.9 },
  { id: "full-refund", name: "Full refund", harness: 0.91, verified: 0.87 },
  { id: "partial", name: "Partial refund", harness: 0.84, verified: 0.72 },
  { id: "dunning", name: "Dunning", harness: 0.8, verified: 0.74 },
  { id: "goodwill", name: "Goodwill credit", harness: 0.77, verified: 0.66 },
  { id: "proposal", name: "Knowledge proposal", harness: 0.92, verified: 0.71 },
  { id: "chargeback", name: "Chargeback draft", harness: 0.73, verified: 0.58 },
];

export function correlation() {
  const xs = taskClasses.map((p) => p.harness);
  const ys = taskClasses.map((p) => p.verified);
  const n = xs.length;
  const mx = xs.reduce((a, b) => a + b, 0) / n;
  const my = ys.reduce((a, b) => a + b, 0) / n;
  let num = 0;
  let dx = 0;
  let dy = 0;
  for (let i = 0; i < n; i++) {
    const a = xs[i] - mx;
    const b = ys[i] - my;
    num += a * b;
    dx += a * a;
    dy += b * b;
  }
  const r = num / Math.sqrt(dx * dy);
  const slope = num / dx;
  const intercept = my - slope * mx;
  return { r, slope, intercept };
}

export type FailureRow = {
  id: string;
  date: string;
  task: string;
  caught: boolean;
  scorer: string;
  proposal?: string;
  traceId: string;
};

export const failures: FailureRow[] = [
  {
    id: "fail_1044",
    date: "24 Dec",
    task: "Partial refund past window",
    caught: true,
    scorer: "Outcome verification",
    proposal: "kp_220",
    traceId: "tr_9f2c1a",
  },
  {
    id: "fail_1041",
    date: "24 Dec",
    task: "Ledger drift on inv_2201",
    caught: true,
    scorer: "Outcome verification",
    proposal: "kp_222",
    traceId: "tr_b1",
  },
  {
    id: "fail_1033",
    date: "23 Dec",
    task: "Goodwill over the cap",
    caught: true,
    scorer: "Knowledge consultation",
    proposal: "kp_221",
    traceId: "tr_ab9011",
  },
  {
    id: "fail_1028",
    date: "23 Dec",
    task: "Legal phrasing missed",
    caught: false,
    scorer: "—",
    traceId: "tr_e3",
  },
  {
    id: "fail_1019",
    date: "22 Dec",
    task: "Evidence packet dp_190",
    caught: true,
    scorer: "Knowledge consultation",
    proposal: "kp_224",
    traceId: "tr_cb1",
  },
  {
    id: "fail_1002",
    date: "21 Dec",
    task: "Address change on a VIP",
    caught: false,
    scorer: "—",
    traceId: "tr_e2",
  },
  {
    id: "fail_0994",
    date: "20 Dec",
    task: "Duplicate capture cap_88",
    caught: true,
    scorer: "Tool accuracy",
    traceId: "tr_b3",
  },
  {
    id: "fail_0980",
    date: "18 Dec",
    task: "Scribe cited a retired rule",
    caught: true,
    scorer: "Knowledge consultation",
    traceId: "tr_k3",
  },
];

export const alerts = [
  {
    id: "a1",
    title: "Silent failure on Refund Resolver",
    detail: "tr_9f2c1a · agent said success, verification failed",
    age: "26m",
    href: "/traces",
    search: { id: "tr_9f2c1a" },
    tone: "fail" as const,
    pref: "silent" as const,
  },
  {
    id: "a2",
    title: "Eval gate failing",
    detail: "Knowledge consultation is under the gate on a1c4e90",
    age: "38m",
    href: "/evals",
    search: {},
    tone: "fail" as const,
    pref: "ci" as const,
  },
  {
    id: "a3",
    title: "Chargeback SOP is stale",
    detail: "Last reviewed 188 days ago",
    age: "1d",
    href: "/knowledge",
    search: { doc: "sop.chargeback" },
    tone: "warn" as const,
    pref: "stale" as const,
  },
];

export const RANGE_LABEL: Record<7 | 30 | 90, string> = {
  7: "18–24 Dec 2026",
  30: "25 Nov–24 Dec 2026",
  90: "26 Sep–24 Dec 2026",
};

export const SHOWCASE_TRACE = "tr_9f2c1a";
export const SILENT_OPEN = agents.reduce((sum, agent) => sum + agent.silentCount, 0);
