import type { Ref } from "react";
import { DRAFT_DAYS, samePublished, type PublishedDocument, type StudioDraft } from "@/lib/studioDrafts";

const action = "rr-focus min-h-10 rounded-control border border-border bg-surface px-3 py-1.5 text-xs font-semibold hover:bg-page disabled:opacity-50";
const savedTime = (draft: StudioDraft) => new Date(draft.savedAt).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const draftName = (draft: StudioDraft) => draft.documentId || draft.fields.targetId.trim() || `New ${draft.kind}`;

// What the draft holds besides its Markdown and eval YAML.
function otherEdits({ documentId, fields, team }: StudioDraft) {
  return [
    team && `Started in the ${team.name} team.`,
    fields.visual && "Includes visual editor changes that are not in the Markdown yet. Restore opens them.",
    documentId && fields.targetId.trim() !== documentId && `Target ID: ${fields.targetId.trim() || "empty"}`,
    fields.attachRoles && `Attached roles: ${fields.attachRoles}`,
    fields.summary && `Summary: ${fields.summary}`,
  ].filter(line => typeof line === "string");
}

type Actions = {
  disabled: boolean;
  onRestore: (draft: StudioDraft) => void;
  onDiscard: (draft: StudioDraft) => void;
};

function Choices({ draft, disabled, onRestore, onDiscard }: Actions & { draft: StudioDraft }) {
  const name = draftName(draft);
  return <div className="flex gap-2">
    <button type="button" className={action} disabled={disabled} aria-label={`Restore edits to ${name}`} onClick={() => onRestore(draft)}>Restore</button>
    <button type="button" className={action} disabled={disabled} aria-label={`Discard edits to ${name}`} onClick={() => onDiscard(draft)}>Discard</button>
  </div>;
}

function Version({ title, document }: { title: string; document: PublishedDocument }) {
  return <div className="min-w-0">
    <h4 className="text-xs font-semibold">{title}</h4>
    <pre tabIndex={0} aria-label={title}
      className="rr-focus mt-1 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-control border border-border bg-page p-2 font-mono text-[11px]">
      {document.markdown}{document.evalYaml && `\n\nEval YAML\n${document.evalYaml}`}
    </pre>
  </div>;
}

/** Saved edits for the document that is open in the editor. */
export function OpenDocumentDrafts({ ref, drafts, published, markdownOf, ...actions }: Actions & {
  ref: Ref<HTMLElement>;
  drafts: StudioDraft[];
  published: PublishedDocument;
  markdownOf: (draft: StudioDraft) => string;
}) {
  if (!drafts.length) return null;
  return <section ref={ref} tabIndex={-1} aria-label="Unsaved edits to this document"
    className="rr-focus scroll-mt-20 space-y-4 rounded-control border border-accent/40 bg-accent-tint p-3 text-sm">
    {drafts.map(draft => {
      const changed = !samePublished(draft.published, published);
      return <div key={draft.id} className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-40 flex-1">
            <h3 className="font-semibold">You have unsaved edits to {draftName(draft)}</h3>
            <p className="mt-0.5 text-xs text-secondary">Last changed {savedTime(draft)}. The editor below shows the published version.</p>
          </div>
          <Choices draft={draft} {...actions} />
        </div>
        {changed && <>
          <p className="text-xs font-semibold text-warn">{draft.published
            ? "The published document changed after you started these edits. Compare both versions before you choose."
            : "These edits did not start from the published document. Compare both versions before you choose."}</p>
          <div className="grid gap-3 xl:grid-cols-2">
            <Version title="Published now" document={published} />
            <Version title="Your unsaved edits" document={{ markdown: markdownOf(draft), evalYaml: draft.fields.evalYaml }} />
          </div>
        </>}
        <ul className="space-y-1 break-words text-xs text-secondary">
          {otherEdits(draft).map(line => <li key={line}>{line}</li>)}
          {Object.entries(draft.fields.sections).map(([section, edit]) => <li key={section}>
            Typed in advanced settings, not in the Markdown yet:
            <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap rounded-control border border-border bg-page p-2 font-mono text-[11px]">{edit.text}</pre>
          </li>)}
        </ul>
      </div>;
    })}
  </section>;
}

/** Saved edits for every other document in this organization. */
export function OtherDrafts({ drafts, documentOf, unavailable, onOpen, ...actions }: Actions & {
  drafts: StudioDraft[];
  documentOf: (draft: StudioDraft) => string | null;
  // The published document exists but could not be opened.
  unavailable: (draft: StudioDraft) => boolean;
  onOpen: (draft: StudioDraft, id: string) => void;
}) {
  if (!drafts.length) return null;
  return <section aria-label="Unsaved edits" className="mb-4 rounded-control border border-border bg-surface p-4 text-sm">
    <h2 className="font-semibold">Unsaved edits</h2>
    <p className="mt-0.5 text-xs text-secondary">Studio keeps these in this browser for {DRAFT_DAYS} days after your last change. They are not staged.</p>
    <ul className="mt-2 divide-y divide-border">
      {drafts.map(draft => {
        const id = documentOf(draft);
        const failed = unavailable(draft);
        return <li key={draft.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
          <div className="min-w-0 break-words">
            <span className="font-medium">{draftName(draft)}</span>
            <span className="block text-xs text-secondary">
              {draft.documentId ? "Edits to a" : "New"} {draft.kind}{draft.team && ` · ${draft.team.name} team`} · {savedTime(draft)}
              {draft.documentId && !id && " · The published document is no longer available"}
              {failed && " · The published document could not be opened, so it can't be compared"}
            </span>
          </div>
          {id && !failed
            ? <button type="button" className={action} disabled={actions.disabled}
                aria-label={`Review edits to ${draftName(draft)}`} onClick={() => onOpen(draft, id)}>Review</button>
            : <Choices draft={draft} {...actions} />}
        </li>;
      })}
    </ul>
  </section>;
}
