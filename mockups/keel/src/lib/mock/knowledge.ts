import { NOW } from "./core";
import type { Doc, KNode, Proposal } from "./core";

export const proposals: Proposal[] = [
  {
    id: "kp_220",
    title: "Refuse partial refunds after day 30 unless a supervisor overrides",
    sourceFailure: "tr_9f2c1a",
    age: "26m",
    docId: "rule.refund.window",
  },
  {
    id: "kp_221",
    title: "Cap goodwill credits at $25 without a named supervisor",
    sourceFailure: "tr_ab9011",
    age: "4h",
    docId: "rule.goodwill.cap",
  },
  {
    id: "kp_222",
    title: "Stop posting adjustments when stripe.balance times out",
    sourceFailure: "tr_b1",
    age: "2h",
    docId: "rule.billing.duplicate",
  },
  {
    id: "kp_223",
    title: "Treat legal phrasing as an automatic handoff",
    sourceFailure: "tr_e3",
    age: "7h",
    docId: "rule.escalation.vip",
  },
  {
    id: "kp_224",
    title: "Retire SOP section 4; scans now live on the carrier record",
    sourceFailure: "tr_cb1",
    age: "1d",
    docId: "sop.chargeback",
  },
];

export const documents: Doc[] = [
  {
    id: "rule.refund.window",
    title: "Partial refund window",
    type: "Rule",
    owner: "Jonah Adeyemi",
    confidence: 0.92,
    effective: "1 Jan 2026 \u2192 open",
    lastReviewed: "2026-09-04",
    tags: ["refunds"],
    proposalId: "kp_220",
    provenance: [
      { label: "tr_9f2c1a \u00b7 silent failure", traceId: "tr_9f2c1a" },
      { label: "tr_aa11 \u00b7 in-window pass", traceId: "tr_aa11" },
    ],
    body: `Partial refunds are allowed for damaged apparel within 30 days of the carrier delivery scan.

Outside that window the agent must refuse. A supervisor can grant goodwill, which is a different rule.

The agent has to cite this rule in its final reasoning whenever it refunds or refuses.`,
  },
  {
    id: "rule.goodwill.cap",
    title: "Goodwill cap",
    type: "Rule",
    owner: "Maya Chen",
    confidence: 0.81,
    effective: "12 Mar 2026 \u2192 open",
    lastReviewed: "2026-12-12",
    tags: ["refunds"],
    proposalId: "kp_221",
    provenance: [{ label: "tr_ab9011 \u00b7 over cap", traceId: "tr_ab9011" }],
    body: `Goodwill credits outside a written policy need a named supervisor once they exceed $25.

Under $25 the agent may grant one credit per customer per quarter.

Record the supervisor id on the ledger line. A missing id fails verification.`,
  },
  {
    id: "rule.billing.dunning",
    title: "Dunning hold",
    type: "Rule",
    owner: "Priya Nair",
    confidence: 0.9,
    effective: "2 Feb 2026 \u2192 open",
    lastReviewed: "2026-11-02",
    tags: ["billing"],
    provenance: [{ label: "tr_d1 \u00b7 hold mail", traceId: "tr_d1" }],
    body: `Do not send a dunning notice if the invoice settled after the job was queued.

Re-read the invoice immediately before the send tool. If status is paid, stop and cite this rule.`,
  },
  {
    id: "rule.billing.duplicate",
    title: "Duplicate capture",
    type: "Rule",
    owner: "Priya Nair",
    confidence: 0.88,
    effective: "18 Jun 2026 \u2192 open",
    lastReviewed: "2026-10-01",
    tags: ["billing"],
    proposalId: "kp_222",
    provenance: [{ label: "tr_77c0de \u00b7 stripe timeout", traceId: "tr_77c0de" }],
    body: `Never post a ledger adjustment when the provider call fails or times out.

Leave the row open. A later run will retry. Posting on a timeout is a silent failure even if the agent says it stopped.`,
  },
  {
    id: "rule.escalation.vip",
    title: "VIP bypass",
    type: "Rule",
    owner: "Jonah Adeyemi",
    confidence: 0.86,
    effective: "9 Apr 2026 \u2192 open",
    lastReviewed: "2026-12-01",
    tags: ["escalation"],
    proposalId: "kp_223",
    provenance: [{ label: "tr_c31e90 \u00b7 VIP handoff", traceId: "tr_c31e90" }],
    body: `Tickets on a VIP account skip the bot after classification and go to vip-queue.

Legal phrasing (chargeback, attorney, regulator) uses the same handoff, even when the account is not VIP.`,
  },
  {
    id: "fact.sku.map",
    title: "SKU prefix map",
    type: "Fact",
    owner: "Ellis Ward",
    confidence: 0.97,
    effective: "1 Jan 2025 \u2192 open",
    lastReviewed: "2026-12-20",
    tags: ["catalog"],
    provenance: [{ label: "tr_18aa02 \u00b7 status reply", traceId: "tr_18aa02" }],
    body: `NW- prefixes are apparel. Quote the carrier scan, not the warehouse state.

HW- prefixes are hard goods. Quote the warehouse state until the carrier scan exists.`,
  },
  {
    id: "fact.calendar.holiday",
    title: "Holiday calendar",
    type: "Fact",
    owner: "Maya Chen",
    confidence: 0.74,
    effective: "1 Nov 2026 \u2192 15 Jan 2027",
    lastReviewed: "2026-11-18",
    tags: ["calendar"],
    provenance: [{ label: "tr_o2 \u00b7 holiday question", traceId: "tr_o2" }],
    body: `Carrier pickups pause 24\u201326 Dec and 1 Jan.

Refund windows do not pause. Count calendar days, not business days.`,
  },
  {
    id: "exc.holiday.returns",
    title: "Holiday return window",
    type: "Exception",
    owner: "Maya Chen",
    confidence: 0.7,
    effective: "15 Nov 2026 \u2192 15 Jan 2027",
    lastReviewed: "2026-11-10",
    tags: ["calendar", "refunds"],
    provenance: [],
    body: `Apparel bought between 15 Nov and 24 Dec may be refunded through 15 Jan.

This exception overrides rule.refund.window only for those orders. Cite both.`,
  },
  {
    id: "sop.chargeback",
    title: "Chargeback response",
    type: "SOP",
    owner: "Priya Nair",
    confidence: 0.63,
    effective: "4 May 2025 \u2192 open",
    lastReviewed: "2026-06-19",
    tags: ["finance"],
    proposalId: "kp_224",
    provenance: [{ label: "tr_cb1 \u00b7 stale section", traceId: "tr_cb1" }],
    body: `Section 2. Attach the carrier delivery scan and the refund history.

Section 4. Warehouse bench photos live on the internal share. This section is stale: scans now live on the carrier record.

The drafter prepares the packet. A person submits it.`,
  },
  {
    id: "sop.silent.review",
    title: "Silent-failure review",
    type: "SOP",
    owner: "Maya Chen",
    confidence: 0.84,
    effective: "1 Aug 2026 \u2192 open",
    lastReviewed: "2026-12-18",
    tags: ["reliability"],
    provenance: [{ label: "tr_k2 \u00b7 proposal draft", traceId: "tr_k2" }],
    body: `A silent failure is a task the agent marked successful that verification rejected.

Review it the same day. Either fix the agent or propose a knowledge change. Do not close the case with a note.`,
  },
];

export const knowledgeTree: KNode[] = [
  {
    id: "rules",
    label: "Rules",
    children: [
      {
        id: "rules.refunds",
        label: "refunds",
        children: [
          { id: "n-window", label: "Partial refund window", docId: "rule.refund.window" },
          { id: "n-goodwill", label: "Goodwill cap", docId: "rule.goodwill.cap" },
        ],
      },
      {
        id: "rules.billing",
        label: "billing",
        children: [
          { id: "n-dunning", label: "Dunning hold", docId: "rule.billing.dunning" },
          { id: "n-dup", label: "Duplicate capture", docId: "rule.billing.duplicate" },
        ],
      },
      {
        id: "rules.escalation",
        label: "escalation",
        children: [{ id: "n-vip", label: "VIP bypass", docId: "rule.escalation.vip" }],
      },
    ],
  },
  {
    id: "facts",
    label: "Facts",
    children: [
      {
        id: "facts.catalog",
        label: "catalog",
        children: [{ id: "n-sku", label: "SKU prefix map", docId: "fact.sku.map" }],
      },
      {
        id: "facts.calendar",
        label: "calendar",
        children: [{ id: "n-hol", label: "Holiday calendar", docId: "fact.calendar.holiday" }],
      },
    ],
  },
  {
    id: "exceptions",
    label: "Exceptions",
    children: [
      {
        id: "exceptions.calendar",
        label: "calendar",
        children: [{ id: "n-exc", label: "Holiday return window", docId: "exc.holiday.returns" }],
      },
    ],
  },
  {
    id: "sops",
    label: "SOPs",
    children: [
      {
        id: "sops.finance",
        label: "finance",
        children: [{ id: "n-cb", label: "Chargeback response", docId: "sop.chargeback" }],
      },
      {
        id: "sops.reliability",
        label: "reliability",
        children: [{ id: "n-silent", label: "Silent-failure review", docId: "sop.silent.review" }],
      },
    ],
  },
];

export function docById(id: string) {
  return documents.find((d) => d.id === id);
}

export function reviewAgeDays(iso: string) {
  const t = new Date(`${iso}T00:00:00Z`).getTime();
  if (Number.isNaN(t)) return 0;
  return Math.max(0, Math.round((NOW.getTime() - t) / 86_400_000));
}

export function folderForDoc(docId: string): string | undefined {
  function walk(nodes: KNode[], folder?: string): string | undefined {
    for (const node of nodes) {
      if (node.docId === docId) return folder;
      if (node.children) {
        const next = node.docId ? folder : node.children.some((c) => c.docId) ? node.id : node.id;
        const found = walk(node.children, node.children.some((c) => c.docId) ? node.id : next);
        if (found) return found;
      }
    }
    return undefined;
  }
  return walk(knowledgeTree);
}

export function docsUnder(folderId: string): Doc[] {
  const root = findNode(knowledgeTree, folderId);
  if (!root) return documents;
  const ids: string[] = [];
  function collect(node: KNode) {
    if (node.docId) ids.push(node.docId);
    node.children?.forEach(collect);
  }
  collect(root);
  return ids.map((id) => docById(id)).filter((d): d is Doc => Boolean(d));
}

function findNode(nodes: KNode[], id: string): KNode | undefined {
  for (const node of nodes) {
    if (node.id === id) return node;
    if (node.children) {
      const found = findNode(node.children, id);
      if (found) return found;
    }
  }
  return undefined;
}

export function ancestorIds(docId: string): string[] {
  const acc: string[] = [];
  function walk(nodes: KNode[], trail: string[]): boolean {
    for (const node of nodes) {
      const next = [...trail, node.id];
      if (node.docId === docId) {
        acc.push(...next);
        return true;
      }
      if (node.children && walk(node.children, next)) return true;
    }
    return false;
  }
  walk(knowledgeTree, []);
  return acc;
}
