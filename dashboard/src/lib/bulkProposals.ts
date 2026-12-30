import { approveOwnerProposal, promoteAuthorProposal, type AuthoringProposal, type AuthoringProposalDetail } from "./api.ts";

export type Blockers = { runs: number; sessions: number };
export type BulkReview = { detail: AuthoringProposalDetail; blockers: Blockers | null } | { error: string };
export type BulkResult = { ok: true } | { ok: false; error: string };

// feedback_review.py adds this when the role differs from the one the chat rule was captured on.
// An earlier approval in the same batch causes it by design.
export const roleChangedWarning = "The role changed since capture. Review the updated role diff before approving.";
export const changedSinceReview = "An earlier approval changed this proposal. Check it again before approving.";

export function isOwnerReviewed(proposal: AuthoringProposal) {
  return Boolean(proposal.feedback_scope || proposal.manager_scope || proposal.id.startsWith("policy-revision-"));
}

/** Publish the revision in this review. The service refuses it if an owner-reviewed proposal has changed. */
export async function approveReviewedProposal(organization: string, detail: AuthoringProposalDetail, confirmWeakening = false) {
  const { id, feedback_scope, manager_scope } = detail.proposal;
  if (feedback_scope && detail.feedback_review_revision) {
    await approveOwnerProposal(organization, "approve-feedback", id, detail.feedback_review_revision);
  } else if (manager_scope && detail.manager_review_revision) {
    await approveOwnerProposal(organization, "approve-manager", id, detail.manager_review_revision);
  } else {
    await promoteAuthorProposal({
      id,
      confirm_security_weakening: confirmWeakening && !isOwnerReviewed(detail.proposal),
      reviewed_policy_revision: detail.policy_review_revision,
    });
  }
}

export function approvalOrder(a: AuthoringProposal, b: AuthoringProposal) {
  return a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id);
}

/** Why this proposal cannot be approved with the others, or null when it can. */
export function holdReason(
  review: BulkReview, included: AuthoringProposal[], organization: string, nameOf: (proposal: AuthoringProposal) => string,
): string | null {
  if ("error" in review) return "Could not load this proposal. " + review.error;
  const { detail, blockers } = review;
  const { proposal } = detail;
  if (proposal.status !== "staged") return `This proposal is already ${proposal.status}.`;
  const reviewError = detail.feedback_review_error ?? detail.manager_review_error ?? detail.policy_review_error;
  if (reviewError) return reviewError;
  if (detail.security_weakening_detected ?? proposal.security_weakening_detected) {
    return isOwnerReviewed(proposal) ? "It removes a safeguard, so it cannot be approved."
      : "It removes a safeguard. Open it to confirm that decision by itself.";
  }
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

function changedLines(diff: string) {
  const lines = diff.split("\n");
  return lines.slice(lines.findIndex(line => line.startsWith("@@"))).filter(line => /^[+-]/.test(line));
}

/**
 * Two rules for one role both edit that role's file, so approving the first moves the second's diff.
 * Accept the new diff only if it does nothing the owner has not already seen.
 */
export function sameChange(reviewed: AuthoringProposalDetail, current: AuthoringProposalDetail, changed: ReadonlySet<string>) {
  const before = reviewed.proposal;
  const after = current.proposal;
  const fields = (detail: AuthoringProposalDetail) => JSON.stringify([
    detail.artifact_markdown, detail.eval_yaml ?? null, detail.proposal.attach_roles, detail.proposal.target_relpath,
  ]);
  if (after.status !== "staged" || after.updated_at !== before.updated_at || fields(reviewed) !== fields(current)) return false;
  if (current.security_weakening_detected || current.feedback_review_error || current.manager_review_error ||
      current.policy_review_error) return false;
  const warnings = [...(reviewed.warnings ?? []), roleChangedWarning];
  if ((current.warnings ?? []).some(warning => !warnings.includes(warning))) return false;
  const failing = reviewed.dry_run_summary?.newly_failing ?? [];
  if ((current.dry_run_summary?.newly_failing ?? []).some(check => !failing.includes(check))) return false;
  return Object.entries(current.diffs ?? {}).every(([file, diff]) => {
    const seen = reviewed.diffs?.[file];
    if (seen === undefined) return false;
    if (!changed.has(file)) return diff === seen;
    const lines = new Set(changedLines(seen));
    return changedLines(diff).every(line => lines.has(line));
  });
}

/** Apply one action at a time. A failure is reported and the rest continue. */
export async function runInOrder<T extends { id: string }>(
  items: T[], act: (item: T) => Promise<unknown>, stopped: () => boolean, onResult: (id: string, result: BulkResult) => void,
) {
  for (const item of items) {
    if (stopped()) return;
    try {
      await act(item);
      onResult(item.id, { ok: true });
    } catch (error) {
      onResult(item.id, { ok: false, error: error instanceof Error ? error.message : String(error) });
    }
  }
}

/** Files this batch edited, and files where a failed approval may or may not have been applied. */
export type BatchFiles = { edited: Set<string>; uncertain: Set<string> };

export function reviewedApproval(
  load: (id: string) => Promise<AuthoringProposalDetail>, approve: (detail: AuthoringProposalDetail) => Promise<unknown>,
  batch: BatchFiles,
) {
  return async (reviewed: AuthoringProposalDetail) => {
    const files = [reviewed.proposal.target_relpath, ...Object.keys(reviewed.diffs ?? {})];
    const moved = files.some(file => batch.edited.has(file));
    let current = reviewed;
    if (moved || files.some(file => batch.uncertain.has(file))) {
      const latest = await load(reviewed.proposal.id);
      if (!sameChange(reviewed, latest, batch.edited)) throw new Error(changedSinceReview);
      // Only an edit made here justifies a newer revision. Otherwise the service must match the reviewed one.
      if (moved) current = latest;
    }
    try {
      await approve(current);
    } catch (error) {
      files.forEach(file => batch.uncertain.add(file));
      throw error;
    }
    files.forEach(file => batch.edited.add(file));
  };
}
