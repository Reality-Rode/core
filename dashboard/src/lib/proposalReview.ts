// The phone page's server uses these rules too, so nothing here may load browser code.
import type { AuthoringProposal, AuthoringProposalDetail } from "./api.ts";

import { orderHold } from "./proposalOrder.ts";

export type Blockers = { runs: number; sessions: number };
export type BulkReview = { detail: AuthoringProposalDetail; blockers: Blockers | null } | { error: string };

export function isOwnerReviewed(proposal: AuthoringProposal) {
  return Boolean(proposal.feedback_scope || proposal.manager_scope || proposal.id.startsWith("policy-revision-"));
}

/** Why this proposal cannot be approved with the others, or null when it can. */
export function holdReason(
  review: BulkReview, included: AuthoringProposal[], organization: string, nameOf: (proposal: AuthoringProposal) => string,
  recordName: (kind: AuthoringProposal["kind"], id: string) => string = (_, id) => id, ahead?: ReadonlySet<string>,
): string | null {
  if ("error" in review) return "Could not load this proposal. " + review.error;
  const { detail, blockers } = review;
  const { proposal } = detail;
  if (proposal.status !== "staged") return `This proposal is already ${proposal.status}.`;
  const reviewError = detail.feedback_review_error ?? detail.manager_review_error ?? detail.policy_review_error;
  if (reviewError) return reviewError;
  const outOfOrder = orderHold(detail.order, recordName, ahead);
  if (outOfOrder) return outOfOrder;
  if (detail.workflow_error) return detail.workflow_error;
  if (detail.hidden_text) return "Part of it looks like a secret and is hidden, so it cannot be reviewed in full here.";
  if (detail.security_weakening_detected ?? proposal.security_weakening_detected) {
    return isOwnerReviewed(proposal) ? "It removes a safeguard, so it cannot be approved."
      : "It removes a safeguard. Open it to confirm that decision by itself.";
  }
  if (detail.restore_outdated) return "The live version changed after this restore was staged. Discard it and restore again.";
  if (detail.live_changed) return `The live ${proposal.kind} changed after this was staged. Open it in Studio to review the new difference.`;
  const scope = proposal.feedback_scope ?? proposal.manager_scope;
  const revision = proposal.feedback_scope ? detail.feedback_review_revision
    : proposal.manager_scope ? detail.manager_review_revision : detail.policy_review_revision;
  if (scope && scope.organization_id !== organization) return "It belongs to another organization.";
  if (isOwnerReviewed(proposal) && !revision) return "Its review is incomplete. Open it to check the details.";
  if (!blockers) return "Could not check for runs and sessions that use it.";
  if (blockers.runs + blockers.sessions > 0) return "A run or session in progress still uses it. Open it to see which.";
  const rival = included.find(other => other.id !== proposal.id && other.target_relpath === proposal.target_relpath);
  if (rival) return `“${nameOf(rival)}” replaces the same ${proposal.kind}. Leave one of them out.`;
  return null;
}
