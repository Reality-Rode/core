import { useEffect, useRef, useState } from "react";
import { ArrowRight, CheckCircle2, GitBranch, MessagesSquare, SlidersHorizontal, X } from "./icons";
import { typeClass } from "./RecordType";
import { WorkflowBudgetEditor, WorkflowChannelEditor } from "./WorkflowChannelEditor";
import { WorkflowRouteEditor } from "./WorkflowRouteEditor";
import { editWorkflowDraft, previewAuthorProposal, type AuthoringPreviewResponse } from "@/lib/api";
import { summarizeEdits, type WorkflowDraft, type WorkflowDraftResult } from "@/lib/workflowDraft";

type Props = {
  id: string;
  path?: string;
  markdown: string;
  evalYaml: string;
  onClose: () => void;
  onApply: (markdown: string, preview: AuthoringPreviewResponse) => void;
};

const sections = [
  ["Handoffs", GitBranch],
  ["Communication", MessagesSquare],
  ["Retry limits", SlidersHorizontal],
] as const;
const button = "rr-focus inline-flex items-center justify-center gap-1.5 rounded-control px-3 py-2 text-xs font-semibold disabled:opacity-50";

export function WorkflowEditor({ id, path, markdown, evalYaml, onClose, onApply }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const [source, setSource] = useState<WorkflowDraftResult>();
  const [draft, setDraft] = useState<WorkflowDraft>();
  const [tab, setTab] = useState("Handoffs");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState<{ markdown: string; preview: AuthoringPreviewResponse }>();
  const [discard, setDiscard] = useState(false);

  useEffect(() => {
    const modal = dialog.current!;
    const controller = new AbortController();
    modal.showModal();
    editWorkflowDraft(id, markdown, undefined, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setSource(result);
      setDraft(result.draft);
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message || "Unable to load this workflow.");
    });
    return () => {
      controller.abort();
      modal.close();
    };
  }, [id, markdown]);

  const changed = draft && JSON.stringify(source?.draft) !== JSON.stringify(draft);
  function close() {
    if (busy) return;
    if (discard) setDiscard(false);
    else if (changed) setDiscard(true);
    else onClose();
  }

  async function check() {
    if (!draft || busy) return;
    setError("");
    setBusy(true);
    try {
      const result = await editWorkflowDraft(id, markdown, draft);
      const preview = await previewAuthorProposal({
        kind: "workflow", target_id: id, target_relpath: path, artifact_markdown: result.artifact_markdown,
        eval_yaml: evalYaml.trim() || null,
      });
      setReview({ markdown: result.artifact_markdown, preview });
      scroll.current?.scrollTo(0, 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to check this draft.");
    } finally {
      setBusy(false);
    }
  }

  const controls = draft && {
    draft, disabled: busy,
    onChange: (next: WorkflowDraft) => { setDraft(next); setError(""); setDiscard(false); },
  };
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
            <p className="mt-1 break-words text-xs text-secondary">{id} · Draft only</p>
          </div>
          <button type="button" className={button + " hover:bg-page"} disabled={busy} onClick={close} aria-label="Close editor"><X /></button>
        </div>
        {!review && <nav aria-label="Workflow settings" className="flex flex-wrap gap-x-2">
          {sections.map(([name, Icon]) => <button type="button" key={name} aria-pressed={tab === name}
            onClick={() => { setTab(name); scroll.current?.scrollTo(0, 0); }}
            className="rr-focus inline-flex items-center gap-1.5 border-b-2 border-transparent px-1 py-2.5 text-xs font-semibold text-secondary aria-pressed:border-accent aria-pressed:text-accent-mid sm:px-3 sm:text-sm">
            <Icon size={15} className="hidden sm:block" />{name}
          </button>)}
        </nav>}
      </header>
      <div ref={scroll} className="min-h-0 overflow-y-auto overscroll-contain bg-page p-3 sm:p-5">
        {review && source && draft ? <Review preview={review.preview} changes={summarizeEdits(source.draft, draft)} /> : controls && source ?
          tab === "Handoffs" ? <WorkflowRouteEditor {...controls} roles={source.roles} policies={source.policies}
            locked={id === "feature-delivery-v2"} /> : tab === "Communication" ?
            <WorkflowChannelEditor {...controls} /> : <WorkflowBudgetEditor {...controls} />
          : <p role="status" className="text-secondary">{error ? "Check the workflow source in the proposal editor." : "Loading steps and permissions…"}</p>}
      </div>
      {error && <p role="alert" className="max-h-32 overflow-auto break-words border-t border-border bg-fail-tint px-4 py-3 text-xs text-fail">
        {error}
      </p>}
      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3 sm:px-6">
        {discard ? <>
          <strong className="text-sm">Discard your edits?</strong>
          <div className="flex gap-2">
            <button type="button" className={button} onClick={() => setDiscard(false)}>Keep editing</button>
            <button type="button" className={button + " border border-border text-fail"} onClick={onClose}>Discard changes</button>
          </div>
        </> : review ? <>
          <button type="button" className={button} onClick={() => setReview(undefined)}>Back to editing</button>
          <button type="button" className={button + " bg-accent text-white"} onClick={() => onApply(review.markdown, review.preview)}>
            Use in proposal <ArrowRight size={15} />
          </button>
        </> : <>
          <button type="button" className={button + " text-secondary"} disabled={!changed || busy} onClick={() => {
            setDraft(source?.draft); setError("");
          }}>Reset edits</button>
          <button type="button" disabled={busy || !draft} onClick={check} className={button + " bg-accent text-white"}>
            {busy ? "Checking…" : "Check changes"} <ArrowRight size={15} />
          </button>
        </>}
      </footer>
    </div>
  </dialog>;
}

function Review({preview, changes}: {preview: AuthoringPreviewResponse; changes: string[]}) {
  return <div className="space-y-3 text-sm">
    <div className="rounded-xl border border-border bg-surface p-4">
      <h3 className="flex items-center gap-2 font-semibold text-pass"><CheckCircle2 />Workflow definition passed</h3>
      <p className="mt-2 text-secondary">The runtime accepted the workflow structure, roles, policies and required delivery gates.
        Execution still depends on local permissions, providers and check runners.</p>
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
