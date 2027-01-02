import type { WorkflowCatalogRow } from "./api";
import type { TeamFlow, TeamGroup, TeamMap } from "./teamMap";
import type { WorkflowDraft, WorkflowStep } from "./workflowDraft";

export type WorkflowPreview = {
  workflow_id: string;
  team_id?: string | null;
  reason: string;
  plan_only: boolean;
  workflow: {
    name: string;
    legacy: boolean;
    steps: WorkflowStep[];
    communication?: Pick<WorkflowDraft["communication"], "edges">;
    budgets?: WorkflowDraft["budgets"];
  };
};

type PlannerSelection =
  | { mode: "discovery" }
  | { mode: "local" | "managed"; flow: TeamFlow }
  | { mode: "unavailable"; message?: string };

export function plannerSelection(
  workflowId: string,
  workflows: WorkflowCatalogRow[],
  map: TeamMap | undefined,
  teams: TeamGroup[],
  teamId?: string,
): PlannerSelection {
  if (!workflowId) return { mode: teamId ? "unavailable" : "discovery" };
  const unavailable = {
    mode: "unavailable" as const,
    message: "The selected workflow is unavailable in this view. Select a current published workflow.",
  };
  const rows = workflows.filter(row => row.id === workflowId);
  const definitions = map?.workflows.filter(flow => flow.id === workflowId);
  if (rows.length !== 1 || definitions?.length !== 1) return unavailable;
  const [flow] = definitions;
  const [row] = rows;
  if (flow.preview_only || !flow.steps.length || row.steps.length !== flow.steps.length ||
      flow.steps.some((step, index) => step.role !== row.steps[index])) return unavailable;

  if (teamId) {
    const installed = teams.filter(team => team.id === teamId);
    if (installed.length !== 1 || !installed[0].workflow_ids.includes(workflowId)) return unavailable;
  }

  if (Array.isArray(flow.communication)) return { mode: "managed", flow };
  if (flow.communication !== null) return unavailable;
  if (!teamId && teams.some(team => team.workflow_ids.includes(workflowId))) {
    return { mode: "unavailable", message: "Choose the intended team in the Team menu, then select its local workflow." };
  }
  return { mode: "local", flow };
}

export function canStartWorkflowPreview(preview?: Awaited<ReturnType<typeof requestWorkflowPreview>>) {
  return preview?.mode === "remote" && preview.preview.workflow.legacy === false;
}

type ManagedPreviewRequest = { task: string; workflow_id?: string; team_id?: string };

export async function requestWorkflowPreview(
  selection: PlannerSelection,
  task: string,
  teamId: string | undefined,
  requestManaged: (payload: ManagedPreviewRequest) => Promise<WorkflowPreview>,
) {
  switch (selection.mode) {
    case "unavailable":
      throw new Error(selection.message || "Select a current published workflow.");
    case "local":
      return { mode: "local" as const, flow: selection.flow };
    default: {
      const preview = await requestManaged({
        task: task.trim(),
        ...(selection.mode === "managed" ? { workflow_id: selection.flow.id } : {}),
        ...(teamId ? { team_id: teamId } : {}),
      });
      if (selection.mode === "managed" && (preview.workflow_id !== selection.flow.id ||
          preview.workflow.legacy !== false || (teamId && preview.team_id !== teamId))) {
        throw new Error("The returned workflow differs from the selected definition or team. Refresh Studio and preview again.");
      }
      return { mode: "remote" as const, preview };
    }
  }
}

export function workflowPlannerError(error: unknown) {
  const detail = error instanceof Error ? error.message : String(error);
  if (/^REFUSE_OPERATOR(?:\s|:|$)/.test(detail)) {
    return "REFUSE_OPERATOR · Ask the organization’s authorized operator to configure a current managed workflow credential in the local Studio server’s protected environment, then retry. For a local session, choose its team and workflow.";
  }
  if (/^REFUSE_ROLLOUT(?:\s|:|$)/.test(detail)) {
    return "REFUSE_ROLLOUT · Ask the authorized operator to check the managed workflow rollout for this organization and repository, then retry.";
  }
  if (/^REFUSE_TEAM(?:\s|:|$)/.test(detail)) {
    return "REFUSE_TEAM · Select the intended installed team and verify that the workflow is published for that team, then preview again.";
  }
  return detail;
}
