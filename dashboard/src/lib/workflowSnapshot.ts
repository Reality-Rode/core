import type { LoadResult, WorkflowPayload } from "./api";

const POLL_DELAY_MS = 10_000;

export type WorkflowSnapshot = {
  payload: WorkflowPayload | null;
  loaded: boolean;
  error: string | null;
  refreshing: boolean;
};

export const initialWorkflowSnapshot: WorkflowSnapshot = {
  payload: null,
  loaded: false,
  error: null,
  refreshing: false,
};

export function createWorkflowSnapshot(
  load: (cacheBust: number, signal: AbortSignal) => Promise<LoadResult<WorkflowPayload | null>>,
  isVisible: () => boolean,
  onChange: (snapshot: WorkflowSnapshot) => void,
) {
  let snapshot = initialWorkflowSnapshot;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let request: AbortController | undefined;
  let follow = false;
  let stopped = false;

  function clearPoll() {
    clearTimeout(timer);
    timer = undefined;
  }

  function schedulePoll() {
    clearPoll();
    if (!stopped && !request && follow && isVisible()) {
      timer = setTimeout(() => {
        if (follow && isVisible()) void refresh();
      }, POLL_DELAY_MS);
    }
  }

  async function refresh() {
    if (stopped || request) return;
    clearPoll();
    const controller = new AbortController();
    request = controller;
    snapshot = { ...snapshot, refreshing: true };
    onChange(snapshot);

    const result = await load(Date.now(), controller.signal).catch(() => null);
    if (controller.signal.aborted) return;

    const data = result?.data;
    const valid = data && typeof data === "object" && !Array.isArray(data);
    const hasSnapshot = valid && (data.ok === true || !!data.session_id || !!data.team_maps
      || Array.isArray(data.sessions) || Array.isArray(data.managed_runs));
    if (hasSnapshot && data.ok !== false && !result?.error) {
      snapshot = { payload: data, loaded: true, error: null, refreshing: false };
    } else {
      // A partial response can supply team maps before run history is available.
      const partial = !result?.error && valid && data.team_maps && Object.keys(data.team_maps).length > 0;
      const payload = snapshot.payload ?? (partial
        ? { ok: false, team_maps: data.team_maps, teams: data.teams }
        : null);
      const error = snapshot.payload
        ? "Unable to refresh the workflow. Showing the last available snapshot."
        : partial
          ? "Workflow history is unavailable. Team maps are still available."
          : "Unable to load the workflow. Try refreshing.";
      snapshot = { payload, loaded: true, error, refreshing: false };
    }
    request = undefined;
    onChange(snapshot);
    schedulePoll();
  }

  return {
    refresh,
    setFollow(nextFollow: boolean) {
      follow = nextFollow;
      schedulePoll();
    },
    visibilityChanged() {
      clearPoll();
      if (follow && isVisible()) void refresh();
    },
    stop() {
      stopped = true;
      clearPoll();
      request?.abort();
    },
  };
}
