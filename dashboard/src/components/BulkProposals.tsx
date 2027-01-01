import { useCallback, useEffect, useRef, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { AlertTriangle, CheckCircle2, XCircle } from "@/components/icons";
import { RecordType } from "@/components/RecordType";
import { Drawer } from "@/components/ui";
import { discardAuthorProposal, getAuthorProposal, listProposalBlockers, type AuthoringProposal } from "@/lib/api";
import {
  approvalOrder, approveReviewedProposal, holdReasons, isOwnerReviewed, reviewedApproval, runInOrder, type BatchFiles, type BulkResult, type BulkReview,
} from "@/lib/bulkProposals";

export type BulkAction = "approve" | "discard";

const button = "rr-focus inline-flex min-h-10 items-center gap-1.5 rounded-control border px-3 py-1.5 text-xs font-medium disabled:opacity-50";
const plain = `${button} border-border bg-surface hover:bg-page`;
const danger = `${button} border-fail/40 bg-fail-tint text-fail`;
const primary = `${button} border-accent bg-accent text-white`;
const count = (total: number) => `${total} ${total === 1 ? "proposal" : "proposals"}`;

export function BulkProposalBar({ total, selected, disabled, onAction, onClear }: {
  total: number;
  selected: number;
  disabled: boolean;
  onAction: (action: BulkAction) => void;
  onClear: () => void;
}) {
  return <div role="group" aria-label="Actions for selected proposals"
    className="flex min-h-14 flex-wrap items-center gap-2 rounded-control border border-border bg-surface px-4 py-2 text-sm">
    <p role="status" className="mr-auto text-secondary">
      {selected ? `${selected} of ${total} staged selected` : "Select staged proposals to approve or discard them together."}
    </p>
    {selected > 0 && <>
      <button type="button" className={plain} onClick={onClear}>Clear selection</button>
      <button type="button" className={danger} disabled={disabled} onClick={() => onAction("discard")}>
        <XCircle size={14} /> Discard…
      </button>
      <button type="button" className={primary} disabled={disabled} onClick={() => onAction("approve")}>
        <CheckCircle2 size={14} /> Review and approve…
      </button>
    </>}
  </div>;
}

export function BulkProposalDrawer({ action, proposals, organization, organizationId, nameOf, recordName, onChanged, onOpen, onClose }: {
  action: BulkAction;
  proposals: AuthoringProposal[];
  organization: string;
  organizationId: string;
  nameOf: (proposal: AuthoringProposal) => string;
  recordName: (kind: AuthoringProposal["kind"], id: string) => string;
  onChanged: () => void;
  onOpen: (id: string) => void;
  onClose: () => void;
}) {
  const approving = action === "approve";
  const [items, setItems] = useState(() => [...proposals].sort(approvalOrder));
  const [reviews, setReviews] = useState<Record<string, BulkReview>>({});
  const [results, setResults] = useState<Record<string, BulkResult>>({});
  const [running, setRunning] = useState(false);
  const [stopping, setStopping] = useState(false);
  const stopped = useRef(false);
  // Outlives one run so continuing after Stop still checks for overlap.
  const batch = useRef<BatchFiles>({ edited: new Set(), uncertain: new Set() });
  const loading = useRef<AbortController | null>(null);
  const summary = useRef<HTMLParagraphElement>(null);

  const check = useCallback(async (ids: string[]) => {
    loading.current?.abort();
    const controller = new AbortController();
    loading.current = controller;
    const { signal } = controller;
    const queue = [...ids];
    const next = async () => {
      for (let id = queue.shift(); id && !signal.aborted; id = queue.shift()) {
        const current = id;
        let review: BulkReview;
        try {
          const [detail, blockers] = await Promise.all([
            getAuthorProposal(current, true, signal, organization),
            listProposalBlockers(organizationId, current, signal)
              .then(({ runs, sessions }) => ({ runs: runs.length, sessions: sessions.length }), () => null),
          ]);
          review = { detail, blockers };
        } catch (error) {
          review = { error: error instanceof Error ? error.message : String(error) };
        }
        if (!signal.aborted) setReviews(all => ({ ...all, [current]: review }));
      }
    };
    // Each check starts local processes, so only two run at once.
    await Promise.all([next(), next()]);
  }, [organization, organizationId]);

  useEffect(() => {
    stopped.current = false;
    if (approving) void check([...proposals].sort(approvalOrder).map(proposal => proposal.id));
    return () => {
      stopped.current = true;
      loading.current?.abort();
    };
  }, [approving, check, proposals]);

  const pending = items.filter(item => !results[item.id]);
  const checking = approving && pending.some(item => !reviews[item.id]);
  const holds = approving ? holdReasons(pending, reviews, organization, nameOf, recordName,
    items.flatMap(item => results[item.id]?.ok ? [item.id] : [])) : new Map<string, string | null>();
  const ready = checking ? [] : pending.filter(item => !holds.get(item.id));
  const failing = ready.filter(item => {
    const review = reviews[item.id];
    return review && "detail" in review && review.detail.dry_run_summary?.newly_failing.length;
  }).length;
  const done = items.filter(item => results[item.id]?.ok).length;
  const failed = items.filter(item => results[item.id]?.ok === false);
  const finished = !running && done + failed.length > 0;

  const run = async () => {
    if (running || !ready.length) return;
    setRunning(true);
    setStopping(false);
    stopped.current = false;
    const record = (id: string, result: BulkResult) => setResults(all => ({ ...all, [id]: result }));
    if (approving) {
      const approve = reviewedApproval(
        id => getAuthorProposal(id, true, undefined, organization),
        detail => approveReviewedProposal(organization, detail),
        batch.current,
      );
      const details = ready.flatMap(item => {
        const review = reviews[item.id];
        return review && "detail" in review ? [{ id: item.id, detail: review.detail }] : [];
      });
      await runInOrder(details, item => approve(item.detail), () => stopped.current, record);
    } else {
      await runInOrder(ready, item => discardAuthorProposal({ id: item.id, reason: "Discarded from Studio" }),
        () => stopped.current, record);
    }
    setRunning(false);
    onChanged();
    requestAnimationFrame(() => summary.current?.focus());
  };

  const retry = () => {
    const ids = items.filter(item => !results[item.id]?.ok).map(item => item.id);
    setResults(all => Object.fromEntries(Object.entries(all).filter(([, result]) => result.ok)));
    if (!approving) return;
    setReviews({});
    void check(ids);
  };

  const close = () => {
    if (!running) return onClose();
    stopped.current = true;
    setStopping(true);
  };

  const past = approving ? "approved" : "discarded";
  return <Drawer open onClose={close} title={approving ? "Review and approve proposals" : "Discard proposals"}
    subtitle={`${count(items.length)} selected`}>
    <div className="space-y-4 text-sm">
      <p className="text-secondary">{approving
        ? "Approving publishes each change to the whole organization, one at a time in the order shown. Read the changes below first."
        : "Discarding closes these proposals without changing anything live. A discarded proposal cannot be reopened."}</p>
      <ul className="space-y-3">
        {items.map(item => {
          const review = reviews[item.id];
          const result = results[item.id];
          const detail = review && "detail" in review ? review.detail : undefined;
          const hold = holds.get(item.id);
          const tests = detail?.dry_run_summary;
          return <li key={item.id} className="space-y-2 rounded-control border border-border bg-surface p-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <h3 className="min-w-0 flex-1 break-words font-semibold">{item.order && <span className="num text-muted">{item.order.position}. </span>}{nameOf(item)}</h3>
              {!running && !result && <button type="button" className="rr-focus -my-2.5 min-h-10 text-xs underline"
                aria-label={`Leave out ${nameOf(item)}`}
                onClick={() => setItems(all => all.filter(other => other.id !== item.id))}>Leave out</button>}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-secondary">
              <RecordType kind={item.kind} compact /><span className="break-all">{recordName(item.kind, item.target_id)}</span>
            </div>
            {result ? <p className={`flex items-start gap-1.5 ${result.ok ? "text-pass" : "text-fail"}`}>
              {result.ok ? <CheckCircle2 size={16} className="mt-0.5 shrink-0" /> : <XCircle size={16} className="mt-0.5 shrink-0" />}
              <span className="min-w-0 break-words">{result.ok ? (approving ? "Approved" : "Discarded") : `Not ${past}. ${result.error}`}</span>
            </p> : approving && !review ? <p className="flex items-center gap-2 text-xs text-secondary">
              <LoaderCircle size={14} aria-hidden="true" className="motion-safe:animate-spin" /> Checking this change…
            </p> : null}
            {!result && hold && <div className="flex items-start gap-1.5 rounded-control border border-warn/40 bg-warn-tint p-2 text-xs text-warn">
              <AlertTriangle size={14} className="mt-0.5 shrink-0" />
              <p className="min-w-0 break-words"><strong>Won’t be approved.</strong> {hold}{" "}
                {!running && <button type="button" className="rr-focus font-semibold underline" onClick={() => onOpen(item.id)}>Open proposal</button>}</p>
            </div>}
            {!result && detail && <>
              {(detail.warnings ?? []).length > 0 && <ul className="list-disc space-y-1 pl-5 text-xs text-warn">
                {detail.warnings?.map((warning, index) => <li key={index}>{warning}</li>)}
              </ul>}
              {tests && <p className="text-xs">
                {tests.after_passed} of {tests.after_total} checks pass after this change, {tests.before_passed} of {tests.before_total} before.
                {tests.newly_failing.length > 0 && <span className="font-semibold text-fail"> Newly failing: {tests.newly_failing.join(", ")}.</span>}
              </p>}
              {item.attach_roles.length > 0 && <p className="text-xs">Added to {item.attach_roles.map(id => recordName("role", id)).join(", ")}</p>}
              {item.kind === "workflow" && !isOwnerReviewed(item) &&
                <p className="text-xs text-secondary">This workflow goes live without joining a team. Open it by itself to choose a team.</p>}
              <details>
                <summary className="rr-focus cursor-pointer text-xs font-semibold">Show what changes</summary>
                {Object.entries(detail.diffs ?? {}).map(([file, diff]) => <div key={file} className="mt-2">
                  <p className="mb-1 break-all font-mono text-[11px] text-muted">{file}</p>
                  <pre className="max-h-60 overflow-auto rounded-control border border-border bg-page p-2.5 font-mono text-[11px]">{diff}</pre>
                </div>)}
                {!Object.keys(detail.diffs ?? {}).length && <p className="mt-2 text-xs text-muted">No difference from the live version.</p>}
              </details>
            </>}
          </li>;
        })}
      </ul>
      {!items.length && <p className="text-secondary">Nothing left to {action}.</p>}
      <div className="sticky -bottom-4 -mx-5 flex flex-wrap items-center justify-end gap-2 border-t border-border bg-surface px-5 py-3">
        <p ref={summary} tabIndex={-1} role="status" className="mr-auto min-w-0 text-xs text-secondary focus:outline-none">
          {running ? (stopping ? "Stopping after the current proposal…" : `${done + failed.length} finished. Working on the next proposal…`)
            : checking ? `Checking ${count(pending.length)}…`
            : finished ? `${done} ${past}.${items.length > done ? ` ${items.length - done} not ${past}.` : ""}`
            : approving && pending.length ? `${ready.length} of ${pending.length} can be approved now.${failing
              ? ` ${count(failing)} would make a check fail.` : ""}` : ""}
        </p>
        {running ? <button type="button" className={plain} disabled={stopping} onClick={close}>Stop</button> : <>
          {(failed.length > 0 || (approving && !checking && holds.size > ready.length)) &&
            <button type="button" className={plain} onClick={retry}>{approving ? "Check again" : "Try again"}</button>}
          <button type="button" className={plain} onClick={onClose}>{finished ? "Close" : "Cancel"}</button>
          {(!finished || ready.length > 0) && <button type="button" className={approving ? primary : danger}
            disabled={!ready.length} onClick={() => void run()}>
            {approving ? "Approve and publish" : "Discard"} {ready.length ? count(ready.length) : ""}
          </button>}
        </>}
      </div>
    </div>
  </Drawer>;
}
