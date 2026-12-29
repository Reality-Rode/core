import type { KnowledgeRow, WorkflowPayload } from "./api";

export function explorerView(query: URLSearchParams, guided = false) {
  const view = query.get("view");
  if (query.has("run") || query.has("session") || view === "runs") return "runs";
  return view === "flow" || (view === null && guided) ? "flow" : "team";
}

export type StudioCatalog = {
  workflow: Pick<WorkflowPayload, "team_maps" | "teams" | "workflow_assignment_team_ids" |
    "workflows" | "default_workflow" | "generated_at">;
  knowledge: KnowledgeRow[] | null;
};

// History may be retained across navigation or a failed refresh. Never let its
// older definitions undo a team edit, or a catalog timestamp date a run.
export function mergeWorkflow(definitions: StudioCatalog["workflow"] | undefined,
                              history: WorkflowPayload | null): WorkflowPayload | null {
  if (!history) return definitions ?? null;
  if (!definitions) return history;
  if (history.ok !== false && history.team_maps &&
      Date.parse(history.generated_at ?? "") > Date.parse(definitions.generated_at ?? "")) return history;
  const { team_maps, teams, workflow_assignment_team_ids, workflows, default_workflow } = definitions;
  return { ...history, team_maps, teams, workflow_assignment_team_ids, workflows, default_workflow };
}

async function readCatalog(orgId: string, signal: AbortSignal): Promise<StudioCatalog> {
  const base = `/data/orgs/${encodeURIComponent(orgId)}`;
  const response = await fetch(`${base}/catalog.json`, { signal, cache: "no-store" });
  if (response.status === 404 || (response.ok && response.headers.get("content-type")?.startsWith("text/html"))) {
    // Older static builds and the read-only viewer only have the scoped legacy paths.
    const readLegacy = async (name: string) => {
      const result = await fetch(`${base}/${name}`, { signal, cache: "no-store" });
      if (!result.ok) throw new Error(`Could not load ${name}`);
      return result.json();
    };
    const [workflow, knowledge] = await Promise.all([
      readLegacy("workflow.json") as Promise<WorkflowPayload>,
      readLegacy("knowledge.json").catch(() => null),
    ]);
    if (!workflow?.team_maps && !Array.isArray(workflow?.workflows)) throw new Error("Invalid legacy workflow catalog");
    const { team_maps, teams, workflow_assignment_team_ids, workflows, default_workflow, generated_at } = workflow;
    return {
      workflow: { team_maps, teams, workflow_assignment_team_ids, workflows, default_workflow, generated_at },
      knowledge: Array.isArray(knowledge) ? knowledge : null,
    };
  }
  if (!response.ok) throw new Error(`Could not load the team catalog (HTTP ${response.status})`);
  const catalog = await response.json() as StudioCatalog;
  if (!catalog?.workflow?.team_maps || !Array.isArray(catalog.knowledge)) throw new Error("Invalid team catalog");
  return catalog;
}

type Request = {
  controller: AbortController;
  promise: Promise<StudioCatalog>;
  subscribers: number;
};

const pending = new Map<string, Request>();

export function loadStudioCatalog(orgId: string, signal: AbortSignal): Promise<StudioCatalog> {
  if (signal.aborted) return Promise.reject(signal.reason);
  let request = pending.get(orgId);
  if (!request || request.controller.signal.aborted) {
    const controller = new AbortController();
    const current: Request = {
      controller,
      promise: readCatalog(orgId, controller.signal).finally(() => {
        if (pending.get(orgId) === current) pending.delete(orgId);
      }),
      subscribers: 0,
    };
    pending.set(orgId, current);
    request = current;
  }
  const current = request;
  current.subscribers += 1;
  return new Promise((resolve, reject) => {
    const release = () => {
      signal.removeEventListener("abort", cancel);
      current.subscribers -= 1;
    };
    const cancel = () => {
      release();
      reject(signal.reason);
      // A replacement effect can subscribe during the same StrictMode commit.
      queueMicrotask(() => {
        if (current.subscribers === 0 && pending.get(orgId) === current) current.controller.abort();
      });
    };
    signal.addEventListener("abort", cancel, { once: true });
    current.promise.then(value => {
      if (signal.aborted) return;
      release();
      resolve(value);
    }, error => {
      if (signal.aborted) return;
      release();
      reject(error);
    });
  });
}
