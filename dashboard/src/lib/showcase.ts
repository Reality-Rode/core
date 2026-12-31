// Rules for the images, video and samples on the Projects page. Imported by node tests, so
// keep it free of "@/" paths and .tsx files.
import { agoWords } from "./projectBoard.ts";

export type PreviewKind = "image" | "video" | "sample";
export type PreviewVersion = {
  sha: string; at: string; number: number; size: number; width: number | null; height: number | null;
  thumb: boolean; stored: boolean; reason?: string | null;
};
export type Preview = {
  id: string; source: "shared" | "auto"; name: string; title: string | null; kind: PreviewKind; pinned: boolean;
  at: string; session_title?: string | null; versions: PreviewVersion[]; more?: number;
};
export type Previews = { list: Preview[]; total: number; excluded: string[] };
export const noPreviews: Previews = { list: [], total: 0, excluded: [] };
export type ShowcaseChange =
  | { action: "pin"; id: string; pinned: boolean }
  | { action: "remove"; id: string }
  | { action: "exclude"; folder: string; excluded: boolean };

export const LATEST_LIMIT = 12;

const time = (value: string) => Date.parse(value) || 0;

// An older service sends no previews at all.
export function readPreviews(reply: { previews?: unknown; previews_total?: unknown; excluded_folders?: unknown }): Previews {
  const list = Array.isArray(reply.previews)
    ? (reply.previews as Preview[]).filter(item => Array.isArray(item?.versions) && item.versions.length > 0) : [];
  return {
    list,
    total: typeof reply.previews_total === "number" ? Math.max(reply.previews_total, list.length) : list.length,
    excluded: Array.isArray(reply.excluded_folders) ? reply.excluded_folders : [],
  };
}

export function splitPreviews(list: Preview[]): { shared: Preview[]; latest: Preview[] } {
  const sorted = [...list].sort((a, b) => Number(b.pinned) - Number(a.pinned) || time(b.at) - time(a.at) || a.id.localeCompare(b.id));
  return { shared: sorted.filter(item => item.source === "shared"), latest: sorted.filter(item => item.source !== "shared") };
}

export const previewUrl = (organization: string, sha: string, thumb = false) =>
  `/api/orgs/${encodeURIComponent(organization)}/previews/${sha}${thumb ? "/thumb" : ""}`;

export const fileName = (name: string) => name.slice(name.lastIndexOf("/") + 1);
export const folderName = (name: string) => name.slice(0, Math.max(0, name.lastIndexOf("/")));
// Excluding a folder covers the folders inside it, in every project.
export const excludingFolder = (folder: string, excluded: string[]) =>
  excluded.find(entry => `${folder}/`.toLowerCase().startsWith(`${entry}/`.toLowerCase())) ?? null;
export const previewTitle = (preview: Pick<Preview, "title" | "name">) => preview.title?.trim() || fileName(preview.name);

export const oldestFirst = (versions: PreviewVersion[]) => [...versions].sort((a, b) => a.number - b.number);

export function versionWords(versions: PreviewVersion[], sha: string): string | null {
  if (versions.length < 2) return null;
  return `Version ${oldestFirst(versions).findIndex(version => version.sha === sha) + 1} of ${versions.length}`;
}

export function previousVersion(versions: PreviewVersion[], sha: string): PreviewVersion | null {
  const ordered = oldestFirst(versions);
  return ordered[ordered.findIndex(version => version.sha === sha) - 1] ?? null;
}

// The service puts the version made in this feature first.
export const chosenVersion = (versions: PreviewVersion[], sha: string) =>
  versions.find(version => version.sha === sha) ?? versions[0];

export function notStoredWords(version: PreviewVersion): string | null {
  if (version.stored) return null;
  if (version.reason === "too_large") return "Too large to keep a copy";
  if (version.reason === "no_space") return "No space left; unpin or remove something";
  if (version.reason === "missing") return "The saved copy is missing";
  return "No copy was saved";
}

export function sizeWords(bytes: number): string {
  if (bytes < 1000) return `${bytes} bytes`;
  if (bytes < 999_500) return `${Math.round(bytes / 1000)} KB`;
  return `${(bytes / 1_000_000).toFixed(1).replace(/\.0$/, "")} MB`;
}

export const excludedWords = (excluded: boolean) => excluded
  ? "New files from this folder will not be picked up in any project of this organization."
  : "New files from this folder will be picked up again in every project of this organization.";

export const mediaCount = (count: number) => count === 1 ? "1 image, video or sample" : `${count} images, videos and samples`;

export const SAMPLE_WORDS = "Sample, runs when you choose Run";
export const SAMPLE_RULE = "A sample can't see the dashboard or your records, and can't load files from the internet. Run only samples you trust.";
export type SampleRun = { run: string; url: string; sha: string };
// What one dashboard tab tells the others.
export type SampleMessage = { type: "run" } | { type: "removed"; id: string };

// Why there is no Run button.
export function sampleNote(version: PreviewVersion, available: boolean): string | null {
  return notStoredWords(version) ?? (available ? null : "Open the dashboard on your computer to run this.");
}

// A run belongs to the version it was started for, while that version still has a saved copy.
export const activeRun = (run: SampleRun | null, version: PreviewVersion) =>
  run && run.sha === version.sha && version.stored ? run : null;

// Only one sample runs at a time, so a run in any tab ends the others.
export const stopsSample = (message: SampleMessage, id: string) =>
  message.type === "run" || (message.type === "removed" && message.id === id);

export function cardLabel(preview: Preview, now: number): string {
  const version = preview.versions[0];
  return [`Open ${preview.kind}: ${previewTitle(preview)}`, preview.kind === "sample" ? "runs when you choose Run" : null, preview.pinned ? "pinned" : null, agoWords(version.at, now),
    versionWords(preview.versions, version.sha), notStoredWords(version)].filter(Boolean).join(", ");
}
