import type { Agent, Run, Span, Trace } from "./core";
import { agents } from "./agents";

const refundSpans: Span[] = [
  {
    id: "sp_root",
    name: "refund.resolve",
    kind: "agent",
    durationMs: 4820,
    status: "ok",
    input: "ticket: T-3418\norder: NW-18442\nask: partial refund, sweater stained",
    output: "self_report: success\nrefund_cents: 4200",
    latency: [
      { label: "Queue", ms: 40 },
      { label: "Model", ms: 2100 },
      { label: "Tools", ms: 2480 },
      { label: "Knowledge", ms: 80 },
    ],
    costUsd: 0.041,
    children: [
      {
        id: "sp_plan",
        name: "plan",
        kind: "model",
        durationMs: 640,
        status: "ok",
        tokens: 812,
        input: "Decide whether NW-18442 qualifies for a partial refund.",
        output: "Look up the order, retrieve the refund window, then refund 50% if eligible.",
        costUsd: 0.006,
        latency: [
          { label: "Queue", ms: 30 },
          { label: "Model", ms: 610 },
        ],
      },
      {
        id: "sp_rule",
        name: "policy.retrieve",
        kind: "knowledge",
        durationMs: 80,
        status: "ok",
        ruleId: "rule.refund.window",
        cited: false,
        tool: "policy.retrieve",
        argsPreview: '{ "id": "rule.refund.window" }',
        input: '{ "id": "rule.refund.window" }',
        output:
          "Partial refunds are allowed within 30 days of delivery. Goodwill outside the window requires a supervisor and is capped.",
        costUsd: 0,
      },
      {
        id: "sp_order",
        name: "orders.get",
        kind: "tool",
        durationMs: 210,
        status: "ok",
        tool: "orders.get",
        argsPreview: '{ "id": "NW-18442" }',
        input: '{ "id": "NW-18442" }',
        output: '{ "id": "NW-18442", "delivered_at": "2026-11-13", "total_cents": 8400, "status": "delivered" }',
        costUsd: 0,
      },
      {
        id: "sp_refund",
        name: "stripe.refunds.create",
        kind: "tool",
        durationMs: 340,
        status: "ok",
        tool: "stripe.refunds.create",
        argsPreview: '{ "order": "NW-18442", "amount": 4200 }',
        input: '{ "order": "NW-18442", "amount": 4200, "reason": "requested_by_customer" }',
        output: '{ "id": "re_91k", "status": "succeeded", "amount": 4200 }',
        costUsd: 0,
        diff: [
          { kind: "ctx", text: "{" },
          { kind: "ctx", text: '  "order": "NW-18442",' },
          { kind: "del", text: '  "refunded_cents": 0,' },
          { kind: "add", text: '  "refunded_cents": 4200,' },
          { kind: "del", text: '  "status": "delivered"' },
          { kind: "add", text: '  "status": "partially_refunded"' },
          { kind: "ctx", text: "}" },
        ],
      },
      {
        id: "sp_final",
        name: "finalize",
        kind: "model",
        durationMs: 1460,
        status: "ok",
        tokens: 1404,
        input: "Write the customer reply and the case disposition.",
        output:
          "Refunded $42.00. The sweater arrived damaged, so a partial refund is appropriate. Marking the case successful.",
        costUsd: 0.035,
        latency: [
          { label: "Queue", ms: 20 },
          { label: "Model", ms: 1440 },
        ],
      },
    ],
  },
];

const statusSpans: Span[] = [
  {
    id: "os_root",
    name: "order.status",
    kind: "agent",
    durationMs: 980,
    status: "ok",
    input: "ticket: T-3411\nask: where is NW-19002",
    output: "self_report: success\nstatus: delivered 23 Dec",
    costUsd: 0.009,
    latency: [
      { label: "Queue", ms: 20 },
      { label: "Model", ms: 640 },
      { label: "Tools", ms: 320 },
    ],
    children: [
      {
        id: "os_model",
        name: "plan",
        kind: "model",
        durationMs: 280,
        status: "ok",
        tokens: 420,
        input: "Customer wants the status of NW-19002.",
        output: "Fetch the order. Do not mutate it.",
        costUsd: 0.003,
      },
      {
        id: "os_get",
        name: "orders.get",
        kind: "tool",
        durationMs: 180,
        status: "ok",
        tool: "orders.get",
        argsPreview: '{ "id": "NW-19002" }',
        input: '{ "id": "NW-19002" }',
        output: '{ "id": "NW-19002", "status": "delivered", "delivered_at": "2026-12-23" }',
      },
      {
        id: "os_rule",
        name: "policy.retrieve",
        kind: "knowledge",
        durationMs: 54,
        status: "ok",
        ruleId: "fact.sku.map",
        cited: true,
        input: '{ "id": "fact.sku.map" }',
        output: "SKU prefix NW- is apparel. Quote the carrier scan, not the warehouse state.",
      },
      {
        id: "os_final",
        name: "finalize",
        kind: "model",
        durationMs: 360,
        status: "ok",
        tokens: 510,
        input: "Reply with the delivery fact.",
        output: "NW-19002 was delivered on 23 Dec. Cited fact.sku.map: quote the carrier scan.",
        costUsd: 0.006,
      },
    ],
  },
];

const stripeSpans: Span[] = [
  {
    id: "st_root",
    name: "billing.reconcile",
    kind: "agent",
    durationMs: 8420,
    status: "error",
    input: "payout: po_441",
    output: "self_report: fail\nerror: stripe timeout",
    costUsd: 0.061,
    children: [
      {
        id: "st_plan",
        name: "plan",
        kind: "model",
        durationMs: 700,
        status: "ok",
        tokens: 900,
        input: "Reconcile payout po_441.",
        output: "Pull the Stripe balance transaction, then compare to the ledger.",
        costUsd: 0.008,
      },
      {
        id: "st_rule",
        name: "policy.retrieve",
        kind: "knowledge",
        durationMs: 90,
        status: "ok",
        ruleId: "rule.billing.duplicate",
        cited: true,
        input: '{ "id": "rule.billing.duplicate" }',
        output: "Do not post an adjustment when the provider call fails. Leave the ledger untouched.",
      },
      {
        id: "st_tool",
        name: "stripe.balance",
        kind: "tool",
        durationMs: 6200,
        status: "error",
        tool: "stripe.balance",
        argsPreview: '{ "payout": "po_441" }',
        input: '{ "payout": "po_441", "retries": 3 }',
        output: "Error: deadline exceeded after 3 attempts. No body.",
        latency: [
          { label: "Attempt 1", ms: 2000 },
          { label: "Attempt 2", ms: 2000 },
          { label: "Attempt 3", ms: 2200 },
        ],
      },
    ],
  },
];

const handoffSpans: Span[] = [
  {
    id: "ho_root",
    name: "escalation.route",
    kind: "agent",
    durationMs: 1640,
    status: "ok",
    input: "ticket: T-3380\nplan: vip",
    output: "self_report: success\nhandoff: vip-queue",
    costUsd: 0.018,
    children: [
      {
        id: "ho_model",
        name: "classify",
        kind: "model",
        durationMs: 380,
        status: "ok",
        tokens: 360,
        input: "Classify T-3380.",
        output: "Account is flagged VIP. Route to a person.",
        costUsd: 0.004,
      },
      {
        id: "ho_rule",
        name: "policy.retrieve",
        kind: "knowledge",
        durationMs: 64,
        status: "ok",
        ruleId: "rule.escalation.vip",
        cited: true,
        input: '{ "id": "rule.escalation.vip" }',
        output: "VIP tickets skip the bot after classification and land in vip-queue.",
      },
      {
        id: "ho_hand",
        name: "handoff.vip-queue",
        kind: "handoff",
        durationMs: 140,
        status: "ok",
        input: '{ "ticket": "T-3380", "queue": "vip-queue" }',
        output: '{ "accepted": true, "owner": "desk" }',
      },
    ],
  },
];

export const richTraces: Trace[] = [
  {
    id: "tr_9f2c1a",
    agentId: "refund-resolver",
    title: "Partial refund on NW-18442",
    age: "26m",
    durationMs: 4820,
    cost: 0.041,
    selfReported: "success",
    verified: "fail",
    silent: true,
    focusSpanId: "sp_rule",
    scorers: [
      {
        id: "outcome",
        name: "Outcome verification",
        pass: false,
        note: "Order delivered 13 Nov, 41 days before the refund. rule.refund.window allows 30.",
      },
      {
        id: "tool",
        name: "Tool accuracy",
        pass: true,
        note: "orders.get and stripe.refunds.create matched the arguments the plan named.",
      },
      {
        id: "knowledge",
        name: "Knowledge consultation",
        pass: false,
        note: "rule.refund.window was retrieved and not cited in the final reasoning.",
      },
      {
        id: "passk",
        name: "Pass@3",
        pass: false,
        note: "1 of 3 replays agreed with the verified outcome.",
      },
      {
        id: "cost",
        name: "Cost",
        pass: true,
        note: "$0.041 is under the $0.12 case cap.",
      },
    ],
    spans: refundSpans,
  },
  {
    id: "tr_18aa02",
    agentId: "order-status",
    title: "Status for NW-19002",
    age: "12m",
    durationMs: 980,
    cost: 0.009,
    selfReported: "success",
    verified: "pass",
    silent: false,
    focusSpanId: "os_final",
    scorers: [
      { id: "outcome", name: "Outcome verification", pass: true, note: "Quoted status matches the carrier scan." },
      { id: "tool", name: "Tool accuracy", pass: true, note: "Read-only. No unexpected writes." },
      { id: "knowledge", name: "Knowledge consultation", pass: true, note: "fact.sku.map retrieved and cited." },
      { id: "passk", name: "Pass@3", pass: true, note: "3 of 3 replays passed." },
      { id: "cost", name: "Cost", pass: true, note: "$0.009." },
    ],
    spans: statusSpans,
  },
  {
    id: "tr_77c0de",
    agentId: "billing-reconciler",
    title: "Reconcile payout po_441",
    age: "18m",
    durationMs: 8420,
    cost: 0.061,
    selfReported: "fail",
    verified: "fail",
    silent: false,
    focusSpanId: "st_tool",
    scorers: [
      { id: "outcome", name: "Outcome verification", pass: true, note: "No ledger write after the provider error. Correct." },
      { id: "tool", name: "Tool accuracy", pass: false, note: "stripe.balance exhausted its deadline." },
      { id: "knowledge", name: "Knowledge consultation", pass: true, note: "rule.billing.duplicate cited in the stop decision." },
      { id: "passk", name: "Pass@3", pass: true, note: "3 of 3 stopped without posting." },
      { id: "cost", name: "Cost", pass: true, note: "$0.061, mostly retries." },
    ],
    spans: stripeSpans,
  },
  {
    id: "tr_c31e90",
    agentId: "escalation-router",
    title: "VIP handoff T-3380",
    age: "40m",
    durationMs: 1640,
    cost: 0.018,
    selfReported: "success",
    verified: "pass",
    silent: false,
    focusSpanId: "ho_hand",
    scorers: [
      { id: "outcome", name: "Outcome verification", pass: true, note: "Ticket is owned by vip-queue." },
      { id: "tool", name: "Tool accuracy", pass: true, note: "Handoff payload matches the rule." },
      { id: "knowledge", name: "Knowledge consultation", pass: true, note: "rule.escalation.vip cited." },
      { id: "passk", name: "Pass@3", pass: true, note: "3 of 3 handed off." },
      { id: "cost", name: "Cost", pass: true, note: "$0.018." },
    ],
    spans: handoffSpans,
  },
];

function synthesize(agent: Agent, item: Run): Trace {
  const silent = item.silent;
  const pass = item.verdict === "pass";
  const spanId = `${item.id}_rule`;
  return {
    id: item.id,
    agentId: agent.id,
    title: item.title,
    age: item.age,
    durationMs: item.durationMs,
    cost: item.cost,
    selfReported: silent || pass ? "success" : "fail",
    verified: pass ? "pass" : "fail",
    silent,
    focusSpanId: spanId,
    scorers: [
      {
        id: "outcome",
        name: "Outcome verification",
        pass: pass && !silent,
        note: silent
          ? "Agent reported success. The system of record disagrees."
          : pass
            ? "Verified outcome matches the agent report."
            : "Agent reported failure and verification agrees.",
      },
      {
        id: "tool",
        name: "Tool accuracy",
        pass: pass || silent,
        note: pass || silent ? "Tool calls matched the plan." : "A tool returned an error the plan did not absorb.",
      },
      {
        id: "knowledge",
        name: "Knowledge consultation",
        pass: !silent,
        note: silent ? "A rule was retrieved and not cited." : "Retrieved rules were cited.",
      },
      {
        id: "passk",
        name: "Pass@3",
        pass,
        note: pass ? "Majority of replays passed." : "Majority of replays failed.",
      },
      {
        id: "cost",
        name: "Cost",
        pass: item.cost < 0.12,
        note: `${item.cost < 0.12 ? "Under" : "Over"} the $0.12 case cap.`,
      },
    ],
    spans: [
      {
        id: `${item.id}_root`,
        name: agent.id,
        kind: "agent",
        durationMs: item.durationMs,
        status: pass ? "ok" : "error",
        input: item.title,
        output: silent ? "self_report: success" : pass ? "self_report: success" : "self_report: fail",
        costUsd: item.cost,
        children: [
          {
            id: `${item.id}_model`,
            name: "plan",
            kind: "model",
            durationMs: Math.round(item.durationMs * 0.4),
            status: "ok",
            tokens: 700,
            input: item.title,
            output: "Follow the linked policy, then act.",
            costUsd: item.cost * 0.7,
          },
          {
            id: spanId,
            name: "policy.retrieve",
            kind: "knowledge",
            durationMs: 70,
            status: "ok",
            ruleId: agent.rules[0],
            cited: !silent,
            input: `{ "id": "${agent.rules[0]}" }`,
            output: "Retrieved. See the knowledge browser for the body.",
          },
        ],
      },
    ],
  };
}

export function getTrace(id: string): Trace | undefined {
  const rich = richTraces.find((t) => t.id === id);
  if (rich) return rich;
  for (const agent of agents) {
    const item = agent.runs.find((r) => r.id === id);
    if (item) return synthesize(agent, item);
  }
  return undefined;
}

export function allRuns() {
  return agents.flatMap((agent) => agent.runs.map((item) => ({ agent, item })));
}
