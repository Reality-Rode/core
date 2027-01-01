import { useEffect, useRef, useState } from "react";
import { ArrowRight, CheckCircle2, GitBranch, MessagesSquare, SlidersHorizontal, X } from "./icons";
import { typeClass } from "./RecordType";
import { WorkflowBudgetEditor, WorkflowChannelEditor } from "./WorkflowChannelEditor";
import { WorkflowRouteEditor } from "./WorkflowRouteEditor";
import { SessionWorkflowSteps } from "./SessionWorkflowSteps";
import { editWorkflowDraft, previewAuthorProposal, type AuthoringPreviewResponse } from "@/lib/api";
import {
  managedWorkflowErrors, sessionWorkflowErrors, summarizeEdits, summarizeSessionEdits, workflowModeError, workflowModes,
  type WorkflowDraft, type WorkflowDraftResult, type WorkflowMode,
} from "@/lib/workflowDraft";
import type { VisualDraft } from "@/lib/studioDrafts";

type Props = {
  id: string;
  path?: string;
  markdown: string;
  evalYaml: string;
  expectedMode?: WorkflowMode;
  workflowTeamId?: string;
  createWorkflow?: true;
  allowedRoles?: string[];
  // Edits kept from an earlier visit.
  initialEdits?: VisualDraft;
  // Called with undefined when the edits match the source again.
  onEdits: (edits: VisualDraft | undefined) => void;
  onClose: () => void;
  onApply: (markdown: string, preview: AuthoringPreviewResponse) => void;
};

const sections = [
  ["Handoffs", GitBranch],
  ["Communication", MessagesSquare],
  ["Retry limits", SlidersHorizontal],
] as const;
const button = "rr-focus inline-flex items-center justify-center gap-1.5 rounded-control px-3 py-2 text-xs font-semibold disabled:opacity-50";

export function WorkflowEditor({ id, path, markdown, evalYaml, expectedMode, workflowTeamId, createWorkflow, allowedRoles, initialEdits, onEdits, onClose, onApply }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const [source, setSource] = useState<WorkflowDraftResult>();
  const [draft, setDraft] = useState<WorkflowDraftResult>();
  const [tab, setTab] = useState("Handoffs");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState<{ markdown: string; preview: AuthoringPreviewResponse }>();
  const [discard, setDiscard] = useState(false);
  const keptEdits = useRef(initialEdits);

  useEffect(() => {
    const modal = dialog.current!;
    const controller = new AbortController();
    modal.showModal();
    editWorkflowDraft(id, markdown, undefined, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (expectedMode && (result.mode ?? "managed") !== expectedMode) {
        setError(`Edit the Markdown to match the selected ${workflowModes[expectedMode].label.toLowerCase()} mode.`);
        return;
      }
      setSource(result);
      const kept = keptEdits.current;
      if (kept?.mode === "session" && result.mode === "session") setDraft({ ...result, draft: kept.draft });
      else if (kept?.mode === "managed" && result.mode !== "session") setDraft({ ...result, draft: kept.draft });
      else setDraft(result);
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message || "Unable to load this workflow.");
    });
    return () => {
      controller.abort();
      modal.close();
    };
  }, [id, markdown, expectedMode]);

  const mode = draft ? draft.mode ?? "managed" : expectedMode;
  const roles = (source?.roles ?? []).filter(role => !allowedRoles || allowedRoles.includes(role) ||
    source?.proposed_roles?.includes(role));
  const invalid = draft?.mode === "session" ? sessionWorkflowErrors(draft.draft, roles) :
    draft ? managedWorkflowErrors(draft.draft, roles, draft.policies) : [];
  const changed = draft && JSON.stringify(source?.draft) !== JSON.stringify(draft.draft);
  const changes = source && draft ? (draft.mode === "session" && source.mode === "session"
    ? summarizeSessionEdits(source.draft, draft.draft) : draft.mode !== "session" && source.mode !== "session"
      ? summarizeEdits(source.draft, draft.draft) : []) : [];
  function close() {
    if (busy) return;
    if (discard) setDiscard(false);
    else if (changed) setDiscard(true);
    else onClose();
  }

  async function check() {
    if (!draft || busy || invalid.length) return;
    setError("");
    setBusy(true);
    try {
      const result = await editWorkflowDraft(id, markdown, draft.draft);
      const preview = await previewAuthorProposal({
        kind: "workflow", target_id: id, target_relpath: path, artifact_markdown: result.artifact_markdown,
        workflow_team_id: workflowTeamId,
        create_workflow: createWorkflow,
        eval_yaml: evalYaml.trim() || null,
      });
      const mismatch = workflowModeError(mode, preview.workflow);
      if (mismatch) throw new Error(mismatch);
      setReview({ markdown: result.artifact_markdown, preview });
      scroll.current?.scrollTo(0, 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to check this draft.");
    } finally {
      setBusy(false);
    }
  }

  const controls = draft && draft.mode !== "session" && {
    draft: draft.draft, disabled: busy,
    onChange: (next: WorkflowDraft) => change({ ...draft, draft: next }),
  };
  function change(next: WorkflowDraftResult) {
    setDraft(next);
    onEdits(JSON.stringify(source?.draft) === JSON.stringify(next.draft) ? undefined
      : next.mode === "session" ? { mode: "session", draft: next.draft } : { mode: "managed", draft: next.draft });
    setError("");
    setDiscard(false);
  }
  return <dialog ref={dialog} aria-labelledby="workflow-editor-title"
    onCancel={e => { e.preventDefault(); close(); }}
    className={typeClass("workflow") + " m-auto w-[min(56rem,96vw)] max-w-none overflow-hidden rounded-2xl border border-border bg-surface text-sm text-fg shadow-xl backdrop:bg-black/35"}>
    <div className="flex max-h-[90dvh] flex-col">
      <header className="border-b border-border px-4 pt-4 sm:px-6">
        <div className="flex items-start justify-between gap-2 pb-3">
          <div className="min-w-0">
            <h2 id="workflow-editor-title" className="flex items-center gap-2 text-lg font-semibold">
              <GitBranch className="text-[var(--rr-ink)]" />{review ? "Review workflow" : "Edit workflow"}
            </h2>
            <p className="mt-1 break-words text-xs text-secondary">{id} · {mode ? workflowModes[mode].label : "Workflow"} · Draft only</p>
            {mode && <p className="mt-1 text-xs text-secondary">{workflowModes[mode].description}</p>}
          </div>
          <button type="button" className={button + " hover:bg-page"} disabled={busy} onClick={close} aria-label="Close editor"><X /></button>
        </div>
        {!review && mode === "managed" && <nav aria-label="Workflow settings" className="flex flex-wrap gap-x-2">
          {sections.map(([name, Icon]) => <button type="button" key={name} aria-pressed={tab === name}
            onClick={() => { setTab(name); scroll.current?.scrollTo(0, 0); }}
            className="rr-focus inline-flex items-center gap-1.5 border-b-2 border-transparent px-1 py-2.5 text-xs font-semibold text-secondary aria-pressed:border-accent aria-pressed:text-accent-mid sm:px-3 sm:text-sm">
            <Icon size={15} className="hidden sm:block" />{name}
          </button>)}
        </nav>}
      </header>
      <div ref={scroll} className="min-h-0 overflow-y-auto overscroll-contain bg-page p-3 sm:p-5">
        {review && mode ? <Review preview={review.preview} changes={changes} mode={mode} /> : draft?.mode === "session" ?
          <SessionWorkflowSteps steps={draft.draft.steps} roles={roles} disabled={busy} fixed={draft.fixed_order}
            onChange={steps => change({ ...draft, draft: { steps } })} /> : controls && source ?
          tab === "Handoffs" ? <WorkflowRouteEditor {...controls} roles={roles} policies={source.policies}
            locked={id === "feature-delivery-v2"} /> : tab === "Communication" ?
            <WorkflowChannelEditor {...controls} /> : <WorkflowBudgetEditor {...controls} />
          : <p role="status" className="text-secondary">{error ? "Check the workflow source in the proposal editor." : "Loading steps and permissions…"}</p>}
      </div>
      {!review && invalid.length > 0 && <ul className="max-h-24 list-disc overflow-auto border-t border-border px-8 py-2 text-xs text-warn" aria-label="Required changes">
        {invalid.map(message => <li key={message}>{message}</li>)}
      </ul>}
      {error && <p role="alert" className="max-h-32 overflow-auto break-words border-t border-border bg-fail-tint px-4 py-3 text-xs text-fail">
        {error}
      </p>}
      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3 sm:px-6">
        {discard ? <>
          <strong className="text-sm">Discard your edits?</strong>
          <div className="flex gap-2">
            <button type="button" className={button} onClick={() => setDiscard(false)}>Keep editing</button>
            <button type="button" className={button + " border border-border text-fail"} onClick={() => { onEdits(undefined); onClose(); }}>Discard changes</button>
          </div>
        </> : review ? <>
          <button type="button" className={button} onClick={() => setReview(undefined)}>Back to editing</button>
          <button type="button" className={button + " bg-accent text-white"} onClick={() => onApply(review.markdown, review.preview)}>
            Use in proposal <ArrowRight size={15} />
          </button>
        </> : <>
          <button type="button" className={button + " text-secondary"} disabled={!changed || busy} onClick={() => {
            if (source) change(source);
          }}>Reset edits</button>
          <button type="button" disabled={busy || !draft || invalid.length > 0} onClick={check} className={button + " bg-accent text-white"}>
            {busy ? "Checking…" : "Check changes"} <ArrowRight size={15} />
          </button>
        </>}
      </footer>
    </div>
  </dialog>;
}

function Review({preview, changes, mode}: {preview: AuthoringPreviewResponse; changes: string[]; mode: WorkflowMode}) {
  return <div className="space-y-3 text-sm">
    <div className="rounded-xl border border-border bg-surface p-4">
      <h3 className="flex items-center gap-2 font-semibold text-pass"><CheckCircle2 />Workflow definition passed</h3>
      <p className="mt-2 text-secondary">{mode === "session"
        ? "RealityRode validated the local session role order."
        : "The runtime accepted the workflow structure, roles, policies and required delivery gates."}</p>
      <p className="mt-2">Preview tests passed · {preview.dry_run_summary.after_passed} of {preview.dry_run_summary.after_total}</p>
      {preview.dry_run_summary.newly_failing.length > 0 && <p className="text-fail">New failures · {preview.dry_run_summary.newly_failing.join(", ")}</p>}
      {preview.warnings.map((warning, i) => <p key={i} className="mt-2 text-warn">{warning}</p>)}
    </div>
    <p className="text-xs text-secondary">Review the changes below. Using this draft updates the proposal editor. Staging and promotion are separate decisions.</p>
    {changes.length > 0 && <ul className="divide-y divide-border rounded-xl border border-border bg-surface">
      {changes.map((item, i) => <li key={i} className="break-words px-4 py-3">{item}</li>)}
    </ul>}
    <details open={!changes.length}><summary className="cursor-pointer text-xs font-semibold">Full proposal diff</summary>
    {Object.entries(preview.diffs).map(([file, diff]) => <div className="overflow-hidden rounded-xl border border-border bg-surface" key={file}>
      <h4 className="break-all border-b border-border px-3 py-2 text-xs font-semibold">{file}</h4>
      <pre className="overflow-auto p-3 text-xs">{diff || "No changes"}</pre>
    </div>)}
    </details>
  </div>;
}
