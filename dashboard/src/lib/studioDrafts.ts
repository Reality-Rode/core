import { useEffect, useMemo, useState } from "react";
import type { WorkflowDraft, SessionWorkflowDraft, WorkflowMode } from "./workflowDraft";

export type DraftKind = "policy" | "role" | "workflow";
export type PublishedDocument = { markdown: string; evalYaml: string };
export type VisualDraft = { mode: "session"; draft: SessionWorkflowDraft } | { mode: "managed"; draft: WorkflowDraft };
// `source` is the section in the Markdown when the text was typed. The text no
// longer applies once that section changes.
export type SectionEdits = Record<string, { source: string; text: string }>;
export type DraftTeam = { id: string; name: string };
export type DraftFields = {
  targetId: string;
  definitionPath?: string;
  newWorkflow: boolean;
  workflowMode?: WorkflowMode;
  workflowIdLocked: boolean;
  attachRoles: string;
  summary: string;
  // Undefined while the editor still shows the generated starter.
  markdown?: string;
  evalYaml: string;
  // Text typed in the workflow settings fields but not yet applied to the Markdown.
  sections: SectionEdits;
  // Edits still open in the visual workflow editor.
  visual?: VisualDraft;
};
export type StudioDraft = {
  id: string;
  organization: string;
  kind: DraftKind;
  // The document this draft was opened from. Null for a new document.
  documentId: string | null;
  // The team selected when the draft was typed. Null for the whole organization.
  team: DraftTeam | null;
  published: PublishedDocument | null;
  fields: DraftFields;
  savedAt: number;
};

export const DRAFT_DAYS = 30;
const PREFIX = "rr.studio.draft.v1:";
const LIFETIME = DRAFT_DAYS * 24 * 60 * 60 * 1000;

// Holds a draft only while the browser refuses to store it. It survives
// moving around the dashboard, but not a reload.
const unstored = new Map<string, StudioDraft>();
const listeners = new Set<() => void>();
const notify = () => listeners.forEach(listener => listener());

function warnBeforeUnload(event: BeforeUnloadEvent) {
  event.preventDefault();
  event.returnValue = "";
}

function syncUnloadWarning() {
  if (typeof window === "undefined") return;
  if (unstored.size) window.addEventListener("beforeunload", warnBeforeUnload);
  else window.removeEventListener("beforeunload", warnBeforeUnload);
}

export const newDraftId = () => Date.now().toString(36) + Math.random().toString(36).slice(2);

// Every checkout is served from the same address, so they all share this browser's
// storage. The server names the folder that holds the organization's documents.
function organizationPrefix(organization: string) {
  const ids = typeof document === "undefined" ? "" : document.querySelector('meta[name="rr-draft-scope"]')?.getAttribute("content") ?? "";
  const [checkout = "", organizations = ""] = ids.split(" ");
  return PREFIX + [organization === "default" ? checkout : organizations, organization].map(encodeURIComponent).join(":") + ":";
}

// Each editing session has its own key, so two tabs or two attempts at the
// same document never overwrite each other.
export function draftKey({ organization, kind, documentId, id }: Pick<StudioDraft, "organization" | "kind" | "documentId" | "id">) {
  return organizationPrefix(organization) + [kind, documentId ?? "", id].map(encodeURIComponent).join(":");
}

const text = (value: unknown) => typeof value === "string";
const optionalText = (value: unknown) => value === undefined || text(value);

function parseDraft(raw: string | null): StudioDraft | null {
  try {
    const draft = JSON.parse(raw ?? "null");
    const { fields, published } = draft;
    const valid = text(draft.id) && text(draft.organization) && ["policy", "role", "workflow"].includes(draft.kind) &&
      (draft.documentId === null || text(draft.documentId)) && Number.isFinite(draft.savedAt) &&
      (published === null || (text(published.markdown) && text(published.evalYaml))) &&
      [fields.targetId, fields.attachRoles, fields.summary, fields.evalYaml].every(text) &&
      [fields.markdown, fields.definitionPath].every(optionalText) &&
      [undefined, "session", "managed"].includes(fields.workflowMode) &&
      fields.sections !== null && typeof fields.sections === "object" && 
      Object.values<{ source: unknown; text: unknown }>(fields.sections).every(edit => text(edit?.source) && text(edit?.text)) &&
      (draft.team === null || (text(draft.team.id) && text(draft.team.name))) &&
      (fields.visual === undefined || (["session", "managed"].includes(fields.visual.mode) && Array.isArray(fields.visual.draft.steps)));
    return valid ? draft : null;
  } catch {
    return null;
  }
}

/** Returns false when the draft is held only in this page. */
export function saveStudioDraft(draft: StudioDraft): boolean {
  const key = draftKey(draft);
  let stored = false;
  let added = !unstored.has(key);
  try {
    added = added && window.localStorage.getItem(key) === null;
    window.localStorage.setItem(key, JSON.stringify(draft));
    stored = true;
  } catch { /* Keep it in this page and warn the owner. */ }
  const moved = stored ? unstored.delete(key) : !unstored.has(key);
  if (!stored) unstored.set(key, draft);
  syncUnloadWarning();
  if (added || moved) notify();
  return stored;
}

/** Moves a draft to a new editing session, without giving up a stored copy for one the browser refused. */
export function moveStudioDraft(from: StudioDraft, to: StudioDraft) {
  const stored = saveStudioDraft(to);
  let hasCopy = false;
  try { hasCopy = window.localStorage.getItem(draftKey(from)) !== null; } catch { /* Nothing was stored. */ }
  if (stored || !hasCopy) removeStudioDraft(from);
}

export function removeStudioDraft(draft: Pick<StudioDraft, "organization" | "kind" | "documentId" | "id">) {
  const key = draftKey(draft);
  let removed = unstored.delete(key);
  try {
    removed = window.localStorage.getItem(key) !== null || removed;
    window.localStorage.removeItem(key);
  } catch { /* Nothing was stored. */ }
  syncUnloadWarning();
  if (removed) notify();
}

export function listStudioDrafts(organization: string, now = Date.now()): StudioDraft[] {
  const prefix = organizationPrefix(organization);
  const drafts = new Map<string, StudioDraft>();
  try {
    const keys = Array.from({ length: window.localStorage.length }, (_, i) => window.localStorage.key(i));
    for (const key of keys) {
      if (!key?.startsWith(prefix)) continue;
      const draft = parseDraft(window.localStorage.getItem(key));
      if (!draft || draft.organization !== organization) continue;
      if (now - draft.savedAt > LIFETIME) window.localStorage.removeItem(key);
      else drafts.set(key, draft);
    }
  } catch { /* Show what this page still holds. */ }
  for (const [key, draft] of unstored) if (draft.organization === organization) drafts.set(key, draft);
  return [...drafts.values()].sort((a, b) => b.savedAt - a.savedAt);
}

export const hasUnstoredDrafts = () => unstored.size > 0;

// A textarea always reports \n, so line endings alone are not an edit.
const normal = (value?: string) => value?.replace(/\r\n/g, "\n");

export function samePublished(a: PublishedDocument | null, b: PublishedDocument | null) {
  return a === b || Boolean(a && b && normal(a.markdown) === normal(b.markdown) && normal(a.evalYaml) === normal(b.evalYaml));
}

export function sameFields(a: DraftFields, b: DraftFields) {
  return a.targetId === b.targetId && a.workflowMode === b.workflowMode && a.attachRoles === b.attachRoles &&
    a.summary === b.summary && normal(a.markdown) === normal(b.markdown) && normal(a.evalYaml) === normal(b.evalYaml) &&
    JSON.stringify([a.sections, a.visual]) === JSON.stringify([b.sections, b.visual]);
}

/** The published document a draft belongs to now, or null when there is none. */
export function draftDocument(draft: StudioDraft, exists: (kind: DraftKind, id: string) => boolean): string | null {
  const target = draft.fields.targetId.trim();
  return [draft.documentId, target].find(id => id && exists(draft.kind, id)) ?? null;
}

/** Calls back when another tab removes this draft, so that the tab still editing it can save it again. */
export function onDraftRemoved(draft: Parameters<typeof draftKey>[0], callback: () => void) {
  const key = draftKey(draft);
  const removed = (event: StorageEvent) => {
    if (event.key === null || (event.key === key && event.newValue === null)) callback();
  };
  window.addEventListener("storage", removed);
  return () => window.removeEventListener("storage", removed);
}

/** Every kept draft except the one being typed, which would otherwise be read again on each key press. */
export function useStudioDrafts(organization: string, enabled: boolean, currentId: string): StudioDraft[] {
  const [version, setVersion] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const refresh = () => setVersion(value => value + 1);
    const otherTab = (event: StorageEvent) => {
      if (event.key === null || event.key.startsWith(PREFIX)) refresh();
    };
    listeners.add(refresh);
    window.addEventListener("storage", otherTab);
    return () => {
      listeners.delete(refresh);
      window.removeEventListener("storage", otherTab);
    };
  }, [enabled]);
  // A new currentId means the last draft was just left, so read its final text.
  return useMemo(() => enabled ? listStudioDrafts(organization).filter(draft => draft.id !== currentId) : [],
    [organization, enabled, currentId, version]);
}
