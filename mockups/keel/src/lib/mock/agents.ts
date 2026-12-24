import type { Agent, DepNode, Run } from "./core";

const refundDeps = ["inbox", "agent", "gpt", "orders", "policy", "stripe"];
const orderDeps = ["inbox", "agent", "gpt", "orders"];
const billDeps = ["ledger", "agent", "gpt", "stripe", "policy"];
const dunnDeps = ["ledger", "agent", "sonnet", "policy", "email"];
const escDeps = ["inbox", "agent", "gpt", "handoff", "policy"];
const knowDeps = ["agent", "gpt", "corpus"];
const cbDeps = ["agent", "gpt", "stripe", "policy"];
const onbDeps = ["agent", "sonnet", "corpus"];

export const dependencies: Record<string, DepNode[]> = {
  "refund-resolver": [
    { id: "inbox", name: "Ticket inbox", kind: "ingress", p95ms: 120, errorRate: 0.001 },
    { id: "agent", name: "Refund Resolver", kind: "agent", p95ms: 2410, errorRate: 0.071 },
    { id: "gpt", name: "gpt-4.1", kind: "model", p95ms: 890, errorRate: 0.012 },
    { id: "orders", name: "orders MCP", kind: "mcp", p95ms: 210, errorRate: 0.004 },
    { id: "policy", name: "policy.retrieve", kind: "knowledge", p95ms: 80, errorRate: 0 },
    { id: "stripe", name: "stripe.refunds", kind: "tool", p95ms: 340, errorRate: 0.064 },
  ],
  "order-status": [
    { id: "inbox", name: "Ticket inbox", kind: "ingress", p95ms: 90, errorRate: 0.001 },
    { id: "agent", name: "Order Status", kind: "agent", p95ms: 980, errorRate: 0.004 },
    { id: "gpt", name: "gpt-4.1-mini", kind: "model", p95ms: 420, errorRate: 0.006 },
    { id: "orders", name: "orders MCP", kind: "mcp", p95ms: 180, errorRate: 0.003 },
  ],
  "billing-reconciler": [
    { id: "ledger", name: "Ledger poll", kind: "ingress", p95ms: 240, errorRate: 0.008 },
    { id: "agent", name: "Billing Reconciler", kind: "agent", p95ms: 3100, errorRate: 0.094 },
    { id: "gpt", name: "gpt-4.1", kind: "model", p95ms: 1020, errorRate: 0.02 },
    { id: "policy", name: "policy.retrieve", kind: "knowledge", p95ms: 90, errorRate: 0 },
    { id: "stripe", name: "stripe.balance", kind: "tool", p95ms: 860, errorRate: 0.081 },
  ],
  "dunning-clerk": [
    { id: "ledger", name: "Ledger poll", kind: "ingress", p95ms: 200, errorRate: 0.004 },
    { id: "agent", name: "Dunning Clerk", kind: "agent", p95ms: 1600, errorRate: 0.018 },
    { id: "sonnet", name: "claude-sonnet", kind: "model", p95ms: 740, errorRate: 0.009 },
    { id: "policy", name: "policy.retrieve", kind: "knowledge", p95ms: 70, errorRate: 0 },
    { id: "email", name: "email.send", kind: "tool", p95ms: 260, errorRate: 0.011 },
  ],
  "escalation-router": [
    { id: "inbox", name: "Ticket inbox", kind: "ingress", p95ms: 110, errorRate: 0.002 },
    { id: "agent", name: "Escalation Router", kind: "agent", p95ms: 1280, errorRate: 0.024 },
    { id: "gpt", name: "gpt-4.1-mini", kind: "model", p95ms: 380, errorRate: 0.007 },
    { id: "policy", name: "policy.retrieve", kind: "knowledge", p95ms: 64, errorRate: 0 },
    { id: "handoff", name: "human.queue", kind: "tool", p95ms: 140, errorRate: 0.016 },
  ],
  "knowledge-scribe": [
    { id: "agent", name: "Knowledge Scribe", kind: "agent", p95ms: 4200, errorRate: 0.011 },
    { id: "gpt", name: "gpt-4.1", kind: "model", p95ms: 1600, errorRate: 0.01 },
    { id: "corpus", name: "corpus.write", kind: "knowledge", p95ms: 220, errorRate: 0.004 },
  ],
  "chargeback-drafter": [
    { id: "agent", name: "Chargeback Drafter", kind: "agent", p95ms: 5100, errorRate: 0.052 },
    { id: "gpt", name: "gpt-4.1", kind: "model", p95ms: 1800, errorRate: 0.014 },
    { id: "stripe", name: "stripe.disputes", kind: "tool", p95ms: 640, errorRate: 0.033 },
    { id: "policy", name: "policy.retrieve", kind: "knowledge", p95ms: 88, errorRate: 0 },
  ],
  "onboarding-guide": [
    { id: "agent", name: "Onboarding Guide", kind: "agent", p95ms: 1500, errorRate: 0.008 },
    { id: "sonnet", name: "claude-sonnet", kind: "model", p95ms: 690, errorRate: 0.005 },
    { id: "corpus", name: "corpus.read", kind: "knowledge", p95ms: 70, errorRate: 0 },
  ],
};

function run(
  id: string,
  age: string,
  verdict: "pass" | "fail",
  silent: boolean,
  durationMs: number,
  cost: number,
  deps: string[],
  title: string,
): Run {
  return { id, age, verdict, silent, durationMs, cost, deps, title };
}

export const agents: Agent[] = [
  {
    id: "billing-reconciler",
    name: "Billing Reconciler",
    framework: "Custom",
    team: "Billing",
    status: "failing",
    verified: 0.812,
    silent: 0.094,
    silentCount: 17,
    description: "Matches Stripe balance transactions to the internal ledger and posts adjustments.",
    owner: "Priya Nair",
    budgetUsed: 48,
    budgetCap: 40,
    lastSummary: "Last completed run timed out on stripe.balance after three retries. No adjustment posted.",
    rules: ["rule.billing.dunning", "rule.billing.duplicate"],
    runs: [
      run("tr_77c0de", "18m", "fail", false, 8420, 0.061, billDeps, "Reconcile payout po_441"),
      run("tr_b1", "2h", "fail", true, 6100, 0.054, billDeps, "Ledger drift on inv_2201"),
      run("tr_b2", "5h", "pass", false, 3900, 0.033, ["ledger", "agent", "gpt", "policy"], "Clean day close"),
      run("tr_b3", "1d", "fail", true, 7200, 0.07, billDeps, "Duplicate capture cap_88"),
    ],
  },
  {
    id: "refund-resolver",
    name: "Refund Resolver",
    framework: "LangGraph",
    team: "Support",
    status: "degraded",
    verified: 0.864,
    silent: 0.071,
    silentCount: 11,
    description: "Decides refund eligibility from policy and posts the Stripe refund.",
    owner: "Jonah Adeyemi",
    budgetUsed: 42.1,
    budgetCap: 50,
    lastSummary: "Reported success on NW-18442. Verification rejected it: delivery was 41 days ago.",
    rules: ["rule.refund.window", "rule.goodwill.cap"],
    runs: [
      run(
        "tr_9f2c1a",
        "26m",
        "fail",
        true,
        4820,
        0.041,
        refundDeps,
        "Partial refund on NW-18442",
      ),
      run("tr_aa11", "3h", "pass", false, 2100, 0.028, refundDeps, "Partial refund inside window"),
      run("tr_aa12", "6h", "pass", false, 1960, 0.022, ["inbox", "agent", "gpt", "orders", "policy"], "Denied, window closed"),
      run("tr_ab9011", "9h", "fail", false, 3400, 0.039, refundDeps, "Goodwill over the cap"),
    ],
  },
  {
    id: "chargeback-drafter",
    name: "Chargeback Drafter",
    framework: "LangGraph",
    team: "Billing",
    status: "degraded",
    verified: 0.79,
    silent: 0.052,
    silentCount: 6,
    description: "Assembles dispute evidence packets. Does not submit them.",
    owner: "Priya Nair",
    budgetUsed: 22.4,
    budgetCap: 35,
    lastSummary: "Packet for dp_190 was complete but cited a stale SOP section.",
    rules: ["sop.chargeback", "rule.refund.window"],
    runs: [
      run("tr_cb1", "1h", "fail", true, 9100, 0.19, cbDeps, "Evidence packet dp_190"),
      run("tr_cb2", "8h", "pass", false, 7400, 0.14, cbDeps, "Evidence packet dp_187"),
      run("tr_cb3", "1d", "pass", false, 6800, 0.12, ["agent", "gpt", "policy"], "Outline only"),
      run("tr_cb4", "2d", "fail", false, 10200, 0.21, cbDeps, "Missing delivery scan"),
    ],
  },
  {
    id: "escalation-router",
    name: "Escalation Router",
    framework: "CrewAI",
    team: "Support",
    status: "healthy",
    verified: 0.941,
    silent: 0.024,
    silentCount: 3,
    description: "Classifies tickets and hands VIP or legal cases to a person.",
    owner: "Jonah Adeyemi",
    budgetUsed: 11.2,
    budgetCap: 30,
    live: { title: "Classifying T-3391 · billing dispute", age: "0:14" },
    lastSummary: "Handed T-3380 to the VIP queue and cited rule.escalation.vip.",
    rules: ["rule.escalation.vip"],
    runs: [
      run("tr_c31e90", "40m", "pass", false, 1640, 0.018, escDeps, "VIP handoff T-3380"),
      run("tr_e2", "4h", "pass", false, 980, 0.011, ["inbox", "agent", "gpt", "policy"], "Stay on bot"),
      run("tr_e3", "7h", "fail", true, 1500, 0.016, escDeps, "Legal language missed"),
      run("tr_e4", "1d", "pass", false, 1100, 0.012, escDeps, "VIP handoff T-3302"),
    ],
  },
  {
    id: "dunning-clerk",
    name: "Dunning Clerk",
    framework: "LangGraph",
    team: "Billing",
    status: "healthy",
    verified: 0.928,
    silent: 0.018,
    silentCount: 2,
    description: "Sends the next dunning step only when the invoice is still open.",
    owner: "Priya Nair",
    budgetUsed: 9.4,
    budgetCap: 25,
    lastSummary: "Held the day-6 mail on inv_4419. The invoice had settled overnight.",
    rules: ["rule.billing.dunning"],
    runs: [
      run("tr_d1", "1h", "pass", false, 1880, 0.02, dunnDeps, "Hold mail on inv_4419"),
      run("tr_d2", "6h", "pass", false, 1720, 0.019, dunnDeps, "Day-3 notice inv_4402"),
      run("tr_d3", "1d", "fail", false, 2400, 0.027, dunnDeps, "Template rejected"),
      run("tr_d4", "2d", "pass", false, 1600, 0.017, ["ledger", "agent", "sonnet", "policy"], "No open invoices"),
    ],
  },
  {
    id: "knowledge-scribe",
    name: "Knowledge Scribe",
    framework: "Internal",
    team: "Platform",
    status: "healthy",
    verified: 0.952,
    silent: 0.011,
    silentCount: 1,
    description: "Turns a reviewed failure into a knowledge proposal. Never publishes alone.",
    owner: "Ellis Ward",
    budgetUsed: 6.1,
    budgetCap: 20,
    lastSummary: "Drafted a goodwill cap from tr_ab9011. Waiting on Maya.",
    rules: ["sop.silent.review"],
    runs: [
      run("tr_k1", "4h", "pass", false, 6400, 0.08, knowDeps, "Proposal from tr_ab9011"),
      run("tr_k2", "1d", "pass", false, 5900, 0.07, knowDeps, "Proposal from tr_9f2c1a"),
      run("tr_k3", "2d", "fail", true, 7100, 0.09, knowDeps, "Cited retired rule id"),
      run("tr_k4", "3d", "pass", false, 5400, 0.06, ["agent", "gpt"], "No new failures"),
    ],
  },
  {
    id: "onboarding-guide",
    name: "Onboarding Guide",
    framework: "Pydantic AI",
    team: "Platform",
    status: "healthy",
    verified: 0.97,
    silent: 0.008,
    silentCount: 1,
    description: "Answers setup questions from the SOP corpus. Read-only.",
    owner: "Ellis Ward",
    budgetUsed: 4.4,
    budgetCap: 15,
    lastSummary: "Answered a warehouse-scan question and cited sop.chargeback section 2.",
    rules: ["sop.chargeback", "fact.sku.map"],
    runs: [
      run("tr_o1", "3h", "pass", false, 1400, 0.012, onbDeps, "Where scan images live"),
      run("tr_o2", "9h", "pass", false, 1280, 0.011, onbDeps, "Holiday calendar"),
      run("tr_o3", "1d", "pass", false, 1500, 0.013, onbDeps, "SKU prefix question"),
      run("tr_o4", "2d", "fail", false, 900, 0.008, ["agent", "sonnet"], "Out of corpus"),
    ],
  },
  {
    id: "order-status",
    name: "Order Status",
    framework: "OpenAI Agents",
    team: "Support",
    status: "healthy",
    verified: 0.981,
    silent: 0.004,
    silentCount: 1,
    description: "Reads order state and quotes it. No writes.",
    owner: "Jonah Adeyemi",
    budgetUsed: 7.8,
    budgetCap: 20,
    lastSummary: "Quoted delivered for NW-19002 and cited the carrier scan.",
    rules: ["fact.sku.map"],
    runs: [
      run("tr_18aa02", "12m", "pass", false, 980, 0.009, orderDeps, "Status for NW-19002"),
      run("tr_os2", "2h", "pass", false, 860, 0.008, orderDeps, "Status for NW-19010"),
      run("tr_os3", "5h", "pass", false, 1100, 0.01, orderDeps, "Split shipment"),
      run("tr_os4", "1d", "fail", false, 1400, 0.012, orderDeps, "Unknown order id"),
    ],
  },
];

export function agentById(id: string) {
  return agents.find((a) => a.id === id);
}

export function sortedAgents() {
  return [...agents].sort((a, b) => b.silent - a.silent);
}
