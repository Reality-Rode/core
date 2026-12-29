import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { ShieldCheck } from "@/components/icons";
import { studioRequest } from "@/components/CodexSetup";
import { canReviewDocuments, documentScope, hasDocumentApproval, matchesDocumentScope, matchingDocumentApprovals, type DocumentReview, type DocumentScope } from "@/lib/workflowDocuments";

const input = "rr-focus mt-1 block min-h-10 w-full rounded-control border border-border bg-surface px-3 py-2 text-sm text-fg";
const button = "rr-focus inline-flex min-h-10 items-center justify-center rounded-control border border-border bg-surface px-3 py-2 text-sm font-semibold hover:bg-page disabled:opacity-50";

type Review = { result: DocumentReview; scope?: DocumentScope };
type Action = "list" | "preview" | "approve" | "revoke";

function expiryLabel(approval: DocumentReview) {
  return approval.expires_at ? new Date(approval.expires_at).toLocaleString() : "Expiry unavailable";
}

export function WorkflowDocuments({ organization, teamId, initialRunId = "" }: {
  organization: string;
  teamId?: string;
  initialRunId?: string;
}) {
  const [runId, setRunId] = useState(initialRunId);
  const [workerId, setWorkerId] = useState("");
  const [paths, setPaths] = useState("");
  const [revision, setRevision] = useState("");
  const [minutes, setMinutes] = useState("15");
  const [handoffs, setHandoffs] = useState(false);
  const [review, setReview] = useState<Review>();
  const [storedApprovals, setStoredApprovals] = useState<DocumentReview[]>([]);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState<Action>();
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const panel = useRef<HTMLElement>(null);
  const { hash } = useLocation();
  useEffect(() => {
    if (hash === "#workflow-documents") panel.current?.scrollIntoView({ block: "start" });
  }, [hash]);

  const scope = documentScope(runId, workerId, paths, revision, minutes, handoffs);
  const current = review?.result;
  const hasStoredApproval = hasDocumentApproval(current);
  const canApprove = Boolean(review?.scope && current && !hasStoredApproval);

  function resetReview() {
    setReview(undefined);
    setStoredApprovals([]);
    setConsent(false);
    setError("");
    setMessage("");
  }

  async function request(action: Action) {
    if (busy || !scope.id) return;
    if (action === "preview" && !canReviewDocuments(scope)) return;
    if (action === "approve" && (!review?.scope || !canApprove || !consent)) return;
    if (action === "revoke" && !hasStoredApproval) return;
    const { id, worker_id } = scope;
    const target = { id, ...(worker_id && { worker_id }) };
    resetReview();
    setBusy(action);
    try {
      if (action === "list") {
        const { approvals } = await studioRequest<{ approvals: DocumentReview[] }>(
          organization, "workflow/documents", { ...target, action },
        );
        const matching = matchingDocumentApprovals(approvals, target, teamId);
        setStoredApprovals(matching);
        if (matching.length === 1) setReview({ result: matching[0] });
        if (!matching.length) setMessage("No stored Studio document approvals match this selection.");
        if (matching.length > 1) setMessage(`${matching.length} stored approvals found. Select one to review.`);
        return;
      }
      const payload = action === "preview" ? { ...scope, action }
        : action === "approve" ? { ...review?.scope, action, version: current?.version }
        : { id, worker_id: current?.agent_id, action, version: current?.version };
      const { documents } = await studioRequest<{ documents: DocumentReview }>(organization, "workflow/documents", payload);
      if (!matchesDocumentScope(documents, action === "revoke" ? { id, worker_id: current?.agent_id } : target, teamId)) {
        setError("The returned approval does not match the selected run, worker, or team.");
        return;
      }
      setReview(action === "revoke" ? undefined : { result: documents, ...(action === "preview" && { scope }) });
      if (action === "approve") setMessage(documents.approved ? "Document access approved." : "Approval could not be confirmed. Check approvals to verify.");
      if (action === "revoke") {
        if (hasDocumentApproval(documents)) {
          setMessage("Revocation could not be confirmed. Check approvals to verify.");
        } else {
          setStoredApprovals(storedApprovals.filter(approval => approval.version !== current?.version));
          setMessage("Document access revoked.");
        }
      }
    } catch (err) {
      const detail = err instanceof Error ? err.message : "";
      if (detail.startsWith("REFUSE_OPERATOR") || detail.startsWith("REFUSE_ROLLOUT")) {
        setError("Document access requires an enabled local workflow rollout and a current operator credential.");
      } else if (detail.startsWith("REFUSE_MODEL")) {
        setError("Select an available Codex model in Studio and preview again.");
      } else if (detail.startsWith("REFUSE_HANDOFF")) {
        setError("This run has received approved project documents. Select Include accepted workflow handoffs to review access to work that may contain project content.");
      } else if (detail.startsWith("REFUSE_CONFLICT")) {
        setError("A local operator grant already covers this worker attempt. Review that grant in the local workflow access configuration.");
      } else if (detail.startsWith("REFUSE_POLICY")) {
        setError("This run no longer matches the active workflow definition or policies. Review the current workflow before requesting access.");
      } else if (detail.startsWith("REFUSE_STALE")) {
        setError(action === "revoke" ? "The approval changed. Check approvals and review it before revoking."
          : "The worker, revision, or approval changed. Preview access again to review the current scope.");
      } else if (action === "approve" || action === "revoke") {
        setError("The approval change could not be confirmed. Check approvals before trying again.");
      } else if (action === "list") {
        setError("Unable to check stored approvals. Verify the run and optional worker ID, then try again.");
      } else {
        setError("No review was available. Check the run, worker assignment, and committed paths, then retry. A pending assignment may need time to become available.");
      }
    } finally {
      setBusy(undefined);
    }
  }

  return <section ref={panel} id="workflow-documents" aria-labelledby="workflow-documents-heading" aria-busy={Boolean(busy)}
    className="scroll-mt-6 space-y-4 rounded-xl border border-border bg-page p-4">
    <div className="flex items-start gap-3">
      <span className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-tint text-accent-mid"><ShieldCheck size={19} /></span>
      <div className="min-w-0">
        <h3 id="workflow-documents-heading" className="text-sm font-semibold">Workflow document access</h3>
        <p className="mt-1 max-w-3xl text-sm leading-6 text-secondary">
          Approve read-only copies of committed files or accepted workflow handoffs for one worker attempt. The worker’s model provider can receive the approved content. Review the scope and expiry before granting access.
        </p>
      </div>
    </div>
    <form onSubmit={event => { event.preventDefault(); void request("preview"); }}>
      <fieldset disabled={Boolean(busy)} className="min-w-0 space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="min-w-0 text-xs font-semibold text-secondary">Run ID
            <input className={input} value={runId} maxLength={256} autoComplete="off" spellCheck={false}
              required onChange={event => { setRunId(event.target.value); resetReview(); }} />
          </label>
          <label className="min-w-0 text-xs font-semibold text-secondary">Worker ID (optional)
            <input className={input} value={workerId} maxLength={256} autoComplete="off" spellCheck={false}
              aria-describedby="workflow-worker-hint" onChange={event => { setWorkerId(event.target.value); resetReview(); }} />
          </label>
        </div>
        <p id="workflow-worker-hint" className="text-xs text-secondary">Leave Worker ID empty to check all workers on the run. A preview uses the selected worker or the current assignment.</p>
        <button type="button" className={button} disabled={!scope.id || Boolean(busy)} onClick={() => void request("list")}>Check approvals</button>
        <div className="grid gap-3 border-t border-border pt-3 sm:grid-cols-2">
          <label className="min-w-0 text-xs font-semibold text-secondary">Git revision (optional)
            <input className={input} value={revision} maxLength={256} autoComplete="off" spellCheck={false}
              placeholder="HEAD" onChange={event => { setRevision(event.target.value); resetReview(); }} />
          </label>
          <label className="min-w-0 text-xs font-semibold text-secondary">Access duration in minutes
            <input className={input} type="number" min="1" max="60" step="1" value={minutes}
              required onChange={event => { setMinutes(event.target.value); resetReview(); }} />
          </label>
        </div>
        <label className="block text-xs font-semibold text-secondary">Repository-relative file paths, one per line
          <textarea rows={3} className={input + " font-mono"} spellCheck={false} value={paths}
            placeholder="docs/design.md" onChange={event => { setPaths(event.target.value); resetReview(); }} />
        </label>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="rr-focus mt-1 accent-accent" checked={handoffs}
            onChange={event => { setHandoffs(event.target.checked); resetReview(); }} />
          Include accepted workflow handoffs. Leave paths empty to approve handoffs only.
        </label>
        <button type="submit" disabled={!canReviewDocuments(scope) || Boolean(busy)} className={button}>Preview access</button>
      </fieldset>
    </form>
    {busy && <p role="status" className="text-sm text-secondary">
      {busy === "list" ? "Checking approvals…" : busy === "preview" ? "Preparing review…" : busy === "approve" ? "Submitting approval…" : "Revoking approval…"}
    </p>}
    {error && <p role="alert" className="rounded-control border border-fail/30 bg-fail-tint p-3 text-sm text-fail">{error}</p>}
    {message && <p role="status" className="text-sm font-medium text-secondary">{message}</p>}
    {storedApprovals.length > 0 && <label className="block text-xs font-semibold text-secondary">Stored approvals
      <select className={input} disabled={Boolean(busy)} value={current?.version ?? ""} onChange={event => {
        const approval = storedApprovals.find(item => item.version === event.target.value);
        setReview(approval && { result: approval });
        setConsent(false);
        setMessage("");
        setError("");
      }}>
        <option value="">Select an approval to review</option>
        {storedApprovals.map(approval => <option value={approval.version} key={approval.version}>
          {approval.agent_id} · {approval.step_id} · Attempt {approval.attempt} · {approval.model} · {approval.approved ? "Expires" : "Expired"} {expiryLabel(approval)}
        </option>)}
      </select>
    </label>}
    {current && <div className="space-y-3 rounded-control border border-border bg-surface p-3">
      <h4 className="text-sm font-semibold">{current.approved ? "Stored approval" : hasStoredApproval ? "Expired approval" : "Review document access"}</h4>
      {hasStoredApproval && !current.approved && <p className="text-sm text-secondary">
        This approval has expired. You can revoke it to remove it from the run’s stored approvals.
      </p>}
      <dl className="grid gap-2 text-xs sm:grid-cols-2">
        {[
          ["Run", current.run_id], ["Team", current.team_id || "Organization only"],
          ["Step", current.step_id], ["Attempt", current.attempt],
          ["Role", current.role_id], ["Worker", current.agent_id],
          ["Model", current.model], ["Git commit", current.revision],
          ["Accepted workflow handoffs", current.accept_handoffs ? "Included" : "Excluded"],
          [hasStoredApproval ? "Expiry" : "Access duration", hasStoredApproval
            ? expiryLabel(current)
            : `${review?.scope?.minutes} minutes after approval`],
        ].map(([label, value]) => <div className="min-w-0" key={label}>
          <dt className="font-semibold text-secondary">{label}</dt>
          <dd className="mt-0.5 break-all font-mono">{value}</dd>
        </div>)}
      </dl>
      {current.protected && current.accept_handoffs && <p className="rounded-control border border-warn/30 bg-warn-tint p-2 text-sm">
        This workflow has received approved documents. Its handoffs may contain content from those documents.
      </p>}
      <div className="border-t border-border pt-3">
        <h5 className="text-xs font-semibold text-secondary">Committed file snapshots</h5>
        {current.files.length > 0 ? <ul className="mt-2 grid gap-2">
          {current.files.map(file => <li key={file.path} className="rounded-control border border-border bg-page p-2 text-xs">
            <div className="break-all font-mono">{file.path}</div>
            <div className="mt-1 break-all font-mono text-secondary">SHA-256 {file.sha256}</div>
          </li>)}
        </ul> : <p className="mt-1 text-sm text-secondary">No files selected.</p>}
      </div>
      {hasStoredApproval && <button type="button" className={button + " border-fail/30 text-fail"}
        disabled={Boolean(busy)} onClick={() => void request("revoke")}>Revoke access</button>}
      {canApprove && <div className="grid gap-3">
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="rr-focus mt-1 accent-accent" checked={consent} disabled={Boolean(busy)}
            onChange={event => setConsent(event.target.checked)} />
          I reviewed this scope and authorize the listed worker and model to receive the selected content.
        </label>
        <button type="button" className="rr-focus w-fit rounded-control bg-accent px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
          disabled={!consent || Boolean(busy)} onClick={() => void request("approve")}>Approve access</button>
      </div>}
    </div>}
  </section>;
}
