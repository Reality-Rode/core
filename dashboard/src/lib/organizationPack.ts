export const MAX_PACK_BYTES = 256 * 1024;
export const MAX_ORGANIZATION_PACK_BYTES = 2 * 1024 * 1024;

export type PackKind = "role" | "policy" | "workflow" | "team" | "organization";
type PackItem = { kind: Exclude<PackKind, "organization"> | "procedure"; id: string; markdown: string };
export type PackImportItem = PackItem & { target_id: string; action: "create" | "rename" | "reuse" };
export type PackExport = { pack: { schema_version: number; items: PackItem[] }; warnings: string[] };
export type PackApplied = { items: PackImportItem[]; warnings: string[] };
export type PackPreview = PackApplied & { token: string; path_scopes?: string[] };

type PackRequest =
  | { action: "export"; kind: PackKind; id: string }
  | { action: "preview"; content: string }
  | { action: "apply"; content: string; token: string; confirm_paths?: true };

export function packFileName(id: string): string {
  return `${id.replace(/[^a-z0-9-]/gi, "-") || "organization"}.rrpack.json`;
}

export function serializePackFile(pack: PackExport["pack"]): string {
  const organizationPack = pack.schema_version === 3;
  const limit = organizationPack ? MAX_ORGANIZATION_PACK_BYTES : MAX_PACK_BYTES;
  const pretty = JSON.stringify(pack, null, 2);
  const encoder = new TextEncoder();
  if (encoder.encode(pretty).length <= limit) return pretty;
  const compact = JSON.stringify(pack);
  if (encoder.encode(compact).length <= limit) return compact;
  throw new Error(`This pack exceeds the ${organizationPack ? "2 MiB" : "256 KiB"} import limit.`);
}

export async function readPackFile(file: Blob): Promise<string> {
  if (!file.size) {
    throw new Error("Choose a nonempty JSON pack (up to 2 MiB for organization packs or 256 KiB for other packs).");
  }
  if (file.size > MAX_ORGANIZATION_PACK_BYTES) {
    throw new Error("This pack exceeds the 2 MiB organization pack limit.");
  }
  let content: string;
  try {
    content = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error("The pack could not be read as UTF-8 text.");
  }
  if (file.size > MAX_PACK_BYTES) {
    let pack: unknown;
    try { pack = JSON.parse(content); } catch { /* Only v3 can use the larger file limit. */ }
    if (!isRecord(pack) || pack.schema_version !== 3) {
      throw new Error("Packs over 256 KiB require an organization pack (version 3).");
    }
  }
  return content;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

function isPackItem(value: unknown): value is PackItem {
  return isRecord(value) &&
    (value.kind === "role" || value.kind === "policy" || value.kind === "workflow" ||
      value.kind === "team" || value.kind === "procedure") &&
    typeof value.id === "string" && typeof value.markdown === "string";
}

function isImportItem(value: unknown): value is PackImportItem {
  return isRecord(value) && typeof value.target_id === "string" &&
    (value.action === "create" || value.action === "rename" || value.action === "reuse") &&
    isPackItem(value);
}

export function requestPack(
  organization: string, request: Extract<PackRequest, { action: "export" }>, signal?: AbortSignal,
): Promise<PackExport>;
export function requestPack(
  organization: string, request: Extract<PackRequest, { action: "preview" }>, signal?: AbortSignal,
): Promise<PackPreview>;
export function requestPack(
  organization: string, request: Extract<PackRequest, { action: "apply" }>, signal?: AbortSignal,
): Promise<PackApplied>;
export async function requestPack(organization: string, request: PackRequest, signal?: AbortSignal) {
  // Studio supplies the URL-encoded organization segment and the desktop authoring capability.
  const token = document.querySelector('meta[name="rr-author-token"]')?.getAttribute("content");
  if (!token || !organization) throw new Error("Open the local desktop Studio to use packs.");
  const response = await fetch(`/api/orgs/${organization}/author/pack`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  const result: unknown = await response.json().catch(() => null);
  if (!response.ok || (isRecord(result) && result.ok === false)) {
    throw new Error(isRecord(result) && typeof result.error === "string"
      ? result.error : `Pack request failed (HTTP ${response.status}).`);
  }
  if (isRecord(result) && Array.isArray(result.warnings) && result.warnings.every(value => typeof value === "string")) {
    const warnings: string[] = result.warnings;
    if (request.action === "export") {
      const { pack } = result;
      if (isRecord(pack) && typeof pack.schema_version === "number" &&
          Array.isArray(pack.items) && pack.items.length && pack.items.every(isPackItem)) {
        // Keep the full server-provided envelope so the download can be imported.
        return { pack: { ...pack, schema_version: pack.schema_version, items: pack.items }, warnings };
      }
    } else if (Array.isArray(result.items) && result.items.length && result.items.every(isImportItem)) {
      const items: PackImportItem[] = result.items;
      if (request.action === "apply") return { items, warnings };
      const { token, path_scopes } = result;
      if (typeof token === "string" && token) {
        if (path_scopes === undefined) return { items, warnings, token };
        if (Array.isArray(path_scopes) && path_scopes.every(value => typeof value === "string" && value.trim())) {
          return { items, warnings, token, path_scopes: path_scopes as string[] };
        }
      }
    }
  }
  throw new Error("Studio returned an invalid pack response.");
}
