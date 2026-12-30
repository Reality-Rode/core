export type GuideSection = { section_id: string; title: string; body: string; image_png?: string };
export type GuideStep = {
  step_id: string;
  title: string;
  action: string;
  success_check: string;
  failure_guidance: string;
  section_ids: string[];
};
export type GuideLink =
  | { role_id: string }
  | { policy_id: string }
  | { workflow_id: string; step_id: string }
  | { workflow_id: string; workflow_revision: string; position: number; role_id: string };
export type GuideDocument = {
  guide_id: string;
  title: string;
  description: string;
  owner: string;
  team_id: string;
  tags: string[];
  steps: GuideStep[];
  sections: GuideSection[];
  links: GuideLink[];
};
export type GuideSummary = Pick<GuideDocument, "guide_id" | "title" | "description" | "owner"> & {
  version: number;
  published_revision: number | null;
};
export type GuideRecord = Pick<GuideSummary, "guide_id" | "version" | "published_revision"> & {
  draft: GuideDocument;
  revisions: { revision: number; document: GuideDocument }[];
};
export type GuideEditor = { document: GuideDocument; record?: GuideRecord };
type GuideEdits = { editor?: GuideEditor; paste: string; split?: GuideSection[] };

export function hasUnsavedGuideEdits({ editor, paste }: GuideEdits): boolean {
  return Boolean(editor && (editor.document !== editor.record?.draft || paste));
}

export function createGuideEditsMemory() {
  const scopes = new Map<string, GuideEdits>();
  return {
    load(organization: string, teamId: string): GuideEdits | undefined {
      return scopes.get(JSON.stringify([organization, teamId]));
    },
    store(organization: string, teamId: string, edits: GuideEdits) {
      const scope = JSON.stringify([organization, teamId]);
      if (hasUnsavedGuideEdits(edits)) scopes.set(scope, edits);
      else scopes.delete(scope);
    },
  };
}

export type GuideTarget = { label: string; link: GuideLink };
export type GuideSource = { kind: "markdown" | "text" | "html" | "captions" | "image"; name: string; text: string };
export type GuideSourceLink = { title: string; url: string };
export type AgentPreview = {
  summary: { title: string; description: string; revision: number; step_count: number; step_id: string } | null;
  step: { step: GuideStep & { position: number }; revision: number } | null;
  errors: string[];
};

type GuideRequests = {
  list: { input: Record<never, never>; output: { guides: GuideSummary[]; targets: GuideTarget[] } };
  get: { input: { guide_id: string }; output: { guide: GuideRecord; targets: GuideTarget[] } };
  split: { input: { markdown: string; existing_sections: GuideSection[] }; output: { sections: GuideSection[] } };
  discover: { input: { url: string }; output: { links: GuideSourceLink[]; url: string } };
  import: { input: { guide_id: string; sources: GuideSource[]; urls: string[] }; output: { document: GuideDocument } };
  preview: { input: { document: GuideDocument; step_id: string | null }; output: { preview: AgentPreview; stale_links: number[]; targets: GuideTarget[] } };
  save: { input: { document: GuideDocument; expected_version: number }; output: { guide: GuideRecord } };
  publish: { input: { guide_id: string; expected_version: number }; output: { guide: GuideRecord } };
  withdraw: { input: { guide_id: string; expected_version: number }; output: { guide: GuideRecord } };
};

export async function guideRequest<Action extends keyof GuideRequests>(
  organization: string, teamId: string, action: Action, input: GuideRequests[Action]["input"], signal?: AbortSignal,
): Promise<GuideRequests[Action]["output"]> {
  const token = document.querySelector('meta[name="rr-author-token"]')?.getAttribute("content");
  if (!token) throw new Error("Open local Studio to edit Guides.");
  const res = await fetch(`/api/orgs/${organization}/author/guides`, {
    method: "POST",
    signal,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ ...input, action, team_id: teamId }),
  });
  const result = await res.json().catch(() => null);
  if (!res.ok || result?.ok !== true) {
    throw new Error(typeof result?.error === "string" ? result.error : "Studio could not reach the Guides library.");
  }
  return result;
}

export const MAX_GUIDE_IMPORT_BYTES = 8 * 1024 * 1024;
export const MAX_GUIDE_SOURCES = 32;
export const MAX_GUIDE_IMAGE_BYTES = 220 * 1024;
const MAX_GUIDE_IMAGE_DIMENSION = 1200;
const importEncoder = new TextEncoder();
const portableId = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/u;

const sourceExtensions = new Map<string, GuideSource["kind"]>([
  [".md", "markdown"], [".txt", "text"], [".html", "html"], [".htm", "html"], [".srt", "captions"], [".vtt", "captions"],
  [".png", "image"], [".jpg", "image"], [".jpeg", "image"], [".webp", "image"],
]);
export const GUIDE_SOURCE_ACCEPT = [...sourceExtensions.keys()].join(",");

const pastedSourceName = "Pasted material";

function guideSourceSize(paste: string, files: File[]): number {
  const pasteSize = paste.trim() ? importEncoder.encode(paste).length + pastedSourceName.length : 0;
  return files.reduce((total, file) =>
    total + (fileSourceKind(file) === "image" ? 0 : file.size) + importEncoder.encode(file.name).length, pasteSize);
}

function fileSourceKind(file: File) {
  return sourceExtensions.get(file.name.slice(file.name.lastIndexOf(".")).toLowerCase());
}

export function guideSourceCount(paste: string, files: File[], pageCount: number): number {
  return files.length + Number(Boolean(paste.trim())) + pageCount;
}

export function validateGuideSources(paste: string, files: File[], pageCount = 0): string | undefined {
  if (guideSourceCount(paste, files, pageCount) > MAX_GUIDE_SOURCES) return "Choose up to 32 sources across pasted material, files and pages.";
  if (guideSourceSize(paste, files) > MAX_GUIDE_IMPORT_BYTES) return "Source material exceeds 8 MiB.";
  const invalid = files.find(file => !fileSourceKind(file));
  if (invalid) return `Unsupported file type for “${invalid.name}”. Choose Markdown, text, HTML, captions or a PNG, JPEG or WebP image.`;
}

async function prepareGuideImage(file: File, signal?: AbortSignal): Promise<string> {
  const header = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const pngHeader = [137, 80, 78, 71, 13, 10, 26, 10].every((byte, index) => header[index] === byte);
  const jpegHeader = header[0] === 255 && header[1] === 216 && header[2] === 255;
  const webpHeader = String.fromCharCode(...header.slice(0, 4)) === "RIFF" && String.fromCharCode(...header.slice(8, 12)) === "WEBP";
  if (!pngHeader && !jpegHeader && !webpHeader) throw new Error("Unsupported image contents.");
  signal?.throwIfAborted();
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Canvas unavailable.");
    let scale = Math.min(1, MAX_GUIDE_IMAGE_DIMENSION / Math.max(bitmap.width, bitmap.height));
    while (true) {
      signal?.throwIfAborted();
      canvas.width = Math.max(1, Math.floor(bitmap.width * scale));
      canvas.height = Math.max(1, Math.floor(bitmap.height * scale));
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const png = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
      if (!png) throw new Error("PNG export unavailable.");
      if (png.size <= MAX_GUIDE_IMAGE_BYTES) {
        const bytes = new Uint8Array(await png.arrayBuffer());
        let binary = "";
        for (let start = 0; start < bytes.length; start += 8192) {
          binary += String.fromCharCode(...bytes.subarray(start, start + 8192));
        }
        return btoa(binary);
      }
      if (canvas.width === 1 && canvas.height === 1) throw new Error("PNG exceeds the size limit.");
      scale *= 0.75;
    }
  } finally {
    bitmap.close();
  }
}

export function guideImageUrl(png: string | undefined): string | undefined {
  if (png && png.length <= Math.ceil(MAX_GUIDE_IMAGE_BYTES / 3) * 4 && /^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/u.test(png)) {
    return `data:image/png;base64,${png}`;
  }
}

export async function readGuideSources(paste: string, files: File[], signal?: AbortSignal, pageCount = 0): Promise<GuideSource[]> {
  const error = validateGuideSources(paste, files, pageCount);
  if (error) throw new Error(error);
  const sources: GuideSource[] = [];
  if (paste.trim()) sources.push({ kind: "markdown", name: pastedSourceName, text: importText(paste, pastedSourceName) });
  for (const file of files) {
    signal?.throwIfAborted();
    const kind = fileSourceKind(file);
    if (!kind) throw new Error("Choose a supported source file.");
    if (kind === "image") {
      try {
        sources.push({ kind, name: file.name, text: await prepareGuideImage(file, signal) });
      } catch {
        signal?.throwIfAborted();
        throw new Error(`Could not prepare “${file.name}”. Choose a readable PNG, JPEG or WebP image.`);
      }
      continue;
    }
    let text: string;
    try {
      text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
    } catch {
      throw new Error(`Choose a readable UTF-8 file for “${file.name}”.`);
    }
    sources.push({ kind, name: file.name, text: importText(text, file.name) });
  }
  signal?.throwIfAborted();
  if (!sources.length && !pageCount) throw new Error("Paste instructional material, choose a source file or add a public lesson URL.");
  if (sources.reduce((total, source) => total + importEncoder.encode(source.text).length + importEncoder.encode(source.name).length, 0) > MAX_GUIDE_IMPORT_BYTES) {
    throw new Error("Source material exceeds 8 MiB after preparing the selected files.");
  }
  return sources;
}

export function guideSourceUrl(value: string): string {
  let url: URL;
  try {
    url = new URL(value.trim());
  } catch {
    throw new Error("Enter a public HTTPS lesson URL.");
  }
  if (url.protocol !== "https:" || url.username || url.password || url.port || url.href.length > 4096) {
    throw new Error("Enter a public HTTPS lesson URL without credentials or a custom port.");
  }
  url.hash = "";
  return url.href;
}

function importRecord(value: unknown, fields: string[], label: string): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const names = Object.keys(value);
    if (fields.length === names.length && fields.every(key => Object.hasOwn(value, key))) {
      return value as Record<string, unknown>;
    }
  }
  throw new Error(`${label} has unexpected or missing fields.`);
}

function importText(value: unknown, label: string, limit = MAX_GUIDE_IMPORT_BYTES, allowEmpty = false): string {
  if (typeof value !== "string" || (!allowEmpty && !value.trim())
    || /[\u0000\uD800-\uDFFF]/u.test(value) || importEncoder.encode(value).length > limit) {
    throw new Error(`${label} is empty, too long or contains invalid text.`);
  }
  return value;
}

function importId(value: unknown, label: string): string {
  if (typeof value !== "string" || value !== value.trim() || !portableId.test(value)) throw new Error(`${label} has an invalid ID.`);
  return value;
}

function importList(value: unknown, label: string): unknown[] {
  if (!Array.isArray(value)) throw new Error(`${label} must be a list.`);
  return value;
}

export async function readGuideImport(file: Blob, guideId: string, teamId: string): Promise<GuideDocument> {
  if (file.size > MAX_GUIDE_IMPORT_BYTES) throw new Error("Guide import exceeds 8 MiB.");
  let input: unknown;
  try {
    input = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()));
  } catch {
    throw new Error("Choose a valid UTF-8 Guide JSON file.");
  }
  const { format, document } = importRecord(input, ["format", "document"], "Guide file");
  if (format !== "realityrode-guide-v1") throw new Error("This Guide import format is unsupported.");
  const data = importRecord(document, ["title", "description", "owner", "tags", "steps", "sections"], "Guide");
  const title = importText(data.title, "Guide title", 160);
  const description = importText(data.description, "When to use this Guide", 300);
  const owner = importText(data.owner, "Guide owner", 160);
  const tags = importList(data.tags, "Tags").map(value => importText(value, "Tag", 64));
  const sectionIds = new Set<string>();
  const sections = importList(data.sections, "Sections").map((value, position): GuideSection => {
    const label = `Section ${position + 1}`;
    const section = importRecord(value, ["section_id", "title", "body"], label);
    const section_id = importId(section.section_id, label);
    if (sectionIds.has(section_id)) throw new Error("Section IDs must be unique.");
    sectionIds.add(section_id);
    return { section_id, title: importText(section.title, `${label} title`, 160), body: importText(section.body, `${label} Markdown`, MAX_GUIDE_IMPORT_BYTES, true) };
  });
  const stepIds = new Set<string>();
  const steps = importList(data.steps, "Steps").map((value, position): GuideStep => {
    const label = `Step ${position + 1}`;
    const data = importRecord(value, ["step_id", "title", "action", "success_check", "failure_guidance", "section_ids"], label);
    const step_id = importId(data.step_id, label);
    if (stepIds.has(step_id)) throw new Error("Step IDs must be unique.");
    stepIds.add(step_id);
    const section_ids = Array.from(new Set(importList(data.section_ids, `${label} references`).map(ref => importId(ref, label))));
    if (section_ids.some(id => !sectionIds.has(id))) throw new Error(`${label} refers to a missing section.`);
    const step = {
      step_id, section_ids,
      title: importText(data.title, `${label} title`, 160),
      action: importText(data.action, `${label} action`),
      success_check: importText(data.success_check, `${label} success check`),
      failure_guidance: importText(data.failure_guidance, `${label} failure guidance`),
    };
    const read = JSON.stringify({ guide_id: guideId, revision: 1, step: { ...step, position } });
    if (importEncoder.encode(read).length > 8192) {
      throw new Error(`${label} exceeds 8 KiB. Move detail into a reference section.`);
    }
    return step;
  });
  if (!steps.length) throw new Error("A Guide needs at least one step.");
  return { guide_id: guideId, team_id: teamId, title, description, owner, tags, sections, steps, links: [] };
}

export function emptyStep(step_id: string): GuideStep {
  return { step_id, title: "", action: "", success_check: "", failure_guidance: "", section_ids: [] };
}

export function emptyGuide(guide_id: string, team_id: string, firstStepId: string): GuideDocument {
  return { guide_id, team_id, title: "", description: "", owner: "", tags: [],
    steps: [emptyStep(firstStepId)], sections: [], links: [] };
}

export function moveGuideStep(steps: GuideStep[], index: number, direction: -1 | 1): GuideStep[] {
  const destination = index + direction;
  if (!steps[index] || destination < 0 || destination >= steps.length) return steps;
  const sorted = [...steps];
  [sorted[index], sorted[destination]] = [sorted[destination], sorted[index]];
  return sorted;
}

export function guideLinkKey(link: GuideLink): string {
  if ("workflow_id" in link) {
    return "step_id" in link
      ? JSON.stringify([link.workflow_id, link.step_id])
      : JSON.stringify([link.workflow_id, link.workflow_revision, link.position, link.role_id]);
  }
  return JSON.stringify("policy_id" in link ? ["policy", link.policy_id] : ["role", link.role_id]);
}

export function describeGuideLink(link: GuideLink): string {
  if ("workflow_id" in link) {
    return `Workflow · ${link.workflow_id} · ${"step_id" in link ? link.step_id : `${link.position + 1}. ${link.role_id}`}`;
  }
  return "policy_id" in link ? `Policy · ${link.policy_id}` : `Role · ${link.role_id}`;
}

type GuideChange = { key: string; label: string; before: string; after: string };

export function compareGuide(previous: GuideDocument | undefined, draft: GuideDocument): GuideChange[] {
  const changes: GuideChange[] = [];
  function compare(key: string, label: string, before: string | undefined, after: string | undefined) {
    if ((before ?? "") !== (after ?? "")) changes.push({ key, label, before: before ?? "", after: after ?? "" });
  }
  compare("title", "Title", previous?.title, draft.title);
  compare("description", "When to use", previous?.description, draft.description);
  compare("owner", "Owner", previous?.owner, draft.owner);
  compare("tags", "Tags", previous?.tags.join(", "), draft.tags.join(", "));
  const linkSummary = (links: GuideLink[]) => links.map(link => {
    const label = describeGuideLink(link);
    return "workflow_revision" in link ? `${label} · ${link.workflow_revision.slice(0, 12)}` : label;
  }).join("\n");
  compare("links", "Agent links", previous && linkSummary(previous.links), linkSummary(draft.links));
  const formatOrder = (steps: GuideStep[] = []) => steps.map(step => `${step.title || "Untitled step"} (${step.step_id})`).join("\n");
  if (previous?.steps.map(step => step.step_id).join() !== draft.steps.map(step => step.step_id).join()) {
    compare("order", "Step order", formatOrder(previous?.steps), formatOrder(draft.steps));
  }
  const oldSteps = new Map(previous?.steps.map(step => [step.step_id, step]));
  const newSteps = new Map(draft.steps.map(step => [step.step_id, step]));
  for (const id of new Set([...oldSteps.keys(), ...newSteps.keys()])) {
    const oldStep = oldSteps.get(id);
    const newStep = newSteps.get(id);
    const name = newStep?.title || oldStep?.title || "Untitled step";
    compare(`${id}-title`, `Step · ${name} · Title`, oldStep?.title, newStep?.title);
    compare(`${id}-action`, `Step · ${name} · Action`, oldStep?.action, newStep?.action);
    compare(`${id}-success`, `Step · ${name} · Success check`, oldStep?.success_check, newStep?.success_check);
    compare(`${id}-failure`, `Step · ${name} · On failure`, oldStep?.failure_guidance, newStep?.failure_guidance);
    const references = (step: GuideStep | undefined, doc: GuideDocument | undefined) =>
      step?.section_ids.map(sectionId => {
        const section = doc?.sections.find(item => item.section_id === sectionId);
        return `${section?.title ?? "Missing section"} (${sectionId})`;
      }).join("\n");
    compare(`${id}-references`, `Step · ${name} · References`, references(oldStep, previous), references(newStep, draft));
  }
  const oldSections = new Map(previous?.sections.map(section => [section.section_id, section]));
  const newSections = new Map(draft.sections.map(section => [section.section_id, section]));
  for (const id of new Set([...oldSections.keys(), ...newSections.keys()])) {
    const oldSection = oldSections.get(id);
    const newSection = newSections.get(id);
    const name = newSection?.title || oldSection?.title || "Untitled section";
    compare(`section-${id}-title`, `Reference · ${name} · Title`, oldSection?.title, newSection?.title);
    compare(`section-${id}-body`, `Reference · ${name} · Markdown`, oldSection?.body, newSection?.body);
    if (oldSection?.image_png !== newSection?.image_png) {
      compare(`section-${id}-image`, `Reference · ${name} · Image`, oldSection?.image_png ? "Previous image" : "", newSection?.image_png ? "Updated image" : "");
    }
  }
  return changes;
}
