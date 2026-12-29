type DocumentTarget = { id: string; worker_id?: string };

export type DocumentScope = DocumentTarget & {
  paths: string[];
  revision?: string;
  minutes: number;
  accept_handoffs: boolean;
};

export type DocumentReview = {
  version: string;
  run_id: string;
  team_id: string | null;
  step_id: string;
  role_id: string;
  agent_id: string;
  model: string;
  revision: string;
  attempt: number;
  files: { path: string; sha256: string }[];
  accept_handoffs: boolean;
  protected: boolean;
  approved: boolean;
  expires_at?: string;
};

export function documentScope(id: string, worker: string, paths: string, revision: string, minutes: string, acceptHandoffs: boolean): DocumentScope {
  return {
    id: id.trim(),
    ...(worker.trim() && { worker_id: worker.trim() }),
    paths: paths.split(/\r?\n/).filter(path => path.trim()),
    ...(revision.trim() && { revision: revision.trim() }),
    minutes: Number(minutes),
    accept_handoffs: acceptHandoffs,
  };
}

export function canReviewDocuments(scope: DocumentScope) {
  return Boolean(scope.id && (scope.paths.length || scope.accept_handoffs) &&
    Number.isInteger(scope.minutes) && scope.minutes >= 1 && scope.minutes <= 60);
}

export function matchesDocumentScope(review: DocumentReview, target: DocumentTarget, team?: string) {
  return review.run_id === target.id && (!target.worker_id || review.agent_id === target.worker_id) &&
    (!team || review.team_id === team);
}

export function hasDocumentApproval(review?: Pick<DocumentReview, "approved" | "expires_at">) {
  return Boolean(review?.approved || review?.expires_at);
}

export function matchingDocumentApprovals(approvals: DocumentReview[], target: DocumentTarget, team?: string) {
  return approvals.filter(approval => hasDocumentApproval(approval) && matchesDocumentScope(approval, target, team));
}
