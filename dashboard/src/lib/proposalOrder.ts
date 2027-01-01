// The phone page's server uses these rules too, so nothing here may load browser code.
import type { AuthoringProposal, ProposalOrder } from "./api.ts";

type Needed = { kind: string; target_id: string };
type NameOf = (kind: AuthoringProposal["kind"], id: string) => string;

/** Why this proposal can't go live yet. Proposals in `ahead` are about to be approved before it. */
export function orderHold(order: ProposalOrder | undefined, nameOf: NameOf, ahead: ReadonlySet<string> = new Set()): string | null {
  const names = (items: Needed[]) => items.map(item => `the ${item.kind} “${nameOf(item.kind as AuthoringProposal["kind"], item.target_id)}”`).join(" and ");
  if (order?.missing.length) return `It needs ${names(order.missing)}, which is not live and not proposed.`;
  const waiting = order?.waiting_on.filter(item => !item.any_of.some(id => ahead.has(id))) ?? [];
  return waiting.length ? `Approve ${names(waiting)} first, because this needs it.` : null;
}

/** Staged proposals in the order they should be approved, then the closed ones as they came. */
export function inOrder(proposals: AuthoringProposal[]): AuthoringProposal[] {
  return [...proposals].sort((a, b) => (a.order?.position ?? Infinity) === (b.order?.position ?? Infinity) ? 0
    : (a.order?.position ?? Infinity) - (b.order?.position ?? Infinity));
}
