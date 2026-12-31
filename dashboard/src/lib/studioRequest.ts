import { geminiSession, generation } from "./studioJobs";

export type WorkflowCandidate = { workflow_id: string; name: string; reason: string };

export type StudioEndpoint =
  | "provider/catalog"
  | "provider/default"
  | "provider/disconnect"
  | "provider/gemini/setup"
  | "provider/status"
  | "provider/configure"
  | "provider/login/start"
  | "provider/login/poll"
  | "provider/login/cancel"
  | "provider/test"
  | "shadow/scenarios"
  | "workflow/preview"
  | "workflow/demo"
  | "workflow/start"
  | "workflow/documents"
  | "watchdog"
  | "project-board"
  | "showcase"
  | "sample"
  | "project/plan"
  | "project/folder"
  | "create-guided-project"
  | "project/instructions";

export class StudioRequestError extends Error {
  constructor(message: string, readonly candidates: WorkflowCandidate[] = []) {
    super(message);
  }
}

export async function studioRequest<T>(
  organization: string,
  endpoint: StudioEndpoint,
  payload?: object,
  signal?: AbortSignal,
): Promise<T> {
  // Use the same document-scoped authorization as the rest of Studio.
  const token = document.querySelector('meta[name="rr-author-token"]')?.getAttribute("content");
  if (!token || !organization) throw new Error("Local Studio authoring is unavailable.");
  if (endpoint === "shadow/scenarios" || endpoint === "project/plan") {
    return generation<T>(organization, token, endpoint, payload, signal ?? new AbortController().signal);
  }
  const body = payload === undefined ? undefined : JSON.stringify(payload);
  const response = await fetch(`/api/orgs/${organization}/author/${endpoint}`, {
    // A board save or a sample's stop finishes even if the tab closes. Browsers cap such bodies at 64 KiB.
    keepalive: (endpoint === "project-board" || endpoint === "sample") && new TextEncoder().encode(body).length < 60_000,
    method: payload === undefined ? "GET" : "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json",
      ...geminiSession(endpoint === "provider/login/start" && !!payload && "provider" in payload && payload.provider === "gemini"),
    },
    body,
    signal,
  });
  const result = (await response.json().catch(() => null)) as
    | (T & { ok: boolean; error?: string; candidates?: WorkflowCandidate[] })
    | null;
  if (!response.ok || result?.ok !== true) {
    throw new StudioRequestError(
      result?.error || `Studio request failed (HTTP ${response.status}).`,
      result?.candidates,
    );
  }
  return result;
}
