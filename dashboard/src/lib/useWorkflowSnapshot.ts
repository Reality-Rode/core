import { useCallback, useEffect, useRef, useState } from "react";
import { loadWorkflow } from "./api";
import { loadStudioCatalog, mergeWorkflow, type StudioCatalog } from "./studioCatalog";
import { createWorkflowSnapshot, initialWorkflowSnapshot, type WorkflowSnapshot } from "./workflowSnapshot";

type CatalogState = {
  orgId: string;
  data: StudioCatalog | null;
  error: string | null;
  refreshing: boolean;
};

export function useWorkflowSnapshot({ orgId, route, needsHistory, waitForHistory, follow }: {
  orgId: string;
  route: string;
  needsHistory: boolean;
  waitForHistory: boolean;
  follow: boolean;
}) {
  const [catalog, setCatalog] = useState<CatalogState>();
  const [history, setHistory] = useState<{ orgId: string; snapshot: WorkflowSnapshot }>();
  const catalogRefresh = useRef<(() => Promise<void>) | null>(null);
  const historyController = useRef<ReturnType<typeof createWorkflowSnapshot> | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let request: Promise<void> | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let retried = false;
    const update = (changes: Omit<CatalogState, "orgId" | "data">, data?: StudioCatalog) => {
      setCatalog(current => {
        const previous = current?.orgId === orgId ? current.data : null;
        const next = data && (data.knowledge !== null || !previous?.knowledge) ? data : previous;
        return { orgId, data: next, ...changes };
      });
    };
    const onFailure = (data?: StudioCatalog) => {
      update({ error: "Unable to load the team catalog. Try refreshing.", refreshing: false }, data);
      if (!retried) {
        retried = true;
        retry = setTimeout(() => void refresh(), 1_000);
      }
    };
    const refresh = () => {
      if (request) return request;
      clearTimeout(retry);
      update({ error: null, refreshing: true });
      request = loadStudioCatalog(orgId, signal).then(data => {
        if (signal.aborted) return;
        if (data.knowledge === null) onFailure(data);
        else update({ error: null, refreshing: false }, data);
      }, () => {
        if (!signal.aborted) onFailure();
      }).finally(() => { request = undefined; });
      return request;
    };
    catalogRefresh.current = refresh;
    void refresh();
    return () => {
      clearTimeout(retry);
      controller.abort();
      catalogRefresh.current = null;
    };
  }, [orgId, route]);

  useEffect(() => {
    if (!needsHistory) return;
    const current = createWorkflowSnapshot(loadWorkflow, () => document.visibilityState === "visible", (snapshot) => {
      setHistory(previous => {
        const last = previous?.orgId === orgId ? previous.snapshot : null;
        const hasLastSnapshot = last?.payload && last.payload.ok !== false;
        return { orgId, snapshot: {
          ...snapshot,
          payload: snapshot.error ? last?.payload ?? snapshot.payload : snapshot.payload ?? last?.payload ?? null,
          loaded: snapshot.loaded || Boolean(last?.loaded),
          error: snapshot.error && hasLastSnapshot
            ? "Unable to refresh the workflow. Showing the last available snapshot."
            : snapshot.error,
        } };
      });
    });
    historyController.current = current;
    document.addEventListener("visibilitychange", current.visibilityChanged);
    void current.refresh();
    return () => {
      document.removeEventListener("visibilitychange", current.visibilityChanged);
      current.stop();
      historyController.current = null;
    };
  }, [orgId, needsHistory, route]);

  useEffect(() => {
    historyController.current?.setFollow(follow);
  }, [orgId, needsHistory, route, follow]);

  const refreshCatalog = useCallback(() => catalogRefresh.current?.(), []);
  const refresh = useCallback(() => {
    void refreshCatalog();
    void historyController.current?.refresh();
  }, [refreshCatalog]);

  const currentCatalog = catalog?.orgId === orgId ? catalog : undefined;
  const currentHistory = needsHistory && history?.orgId === orgId ? history.snapshot : initialWorkflowSnapshot;
  const definitions = currentCatalog?.data?.workflow;
  const full = currentHistory.payload;
  const payload = mergeWorkflow(definitions, full);
  const teamsLoaded = Boolean(definitions || currentHistory.loaded || currentCatalog?.error);

  return {
    payload,
    teamOnly: Boolean(payload && (!full || full.ok === false)),
    teamsLoaded,
    loaded: currentHistory.loaded || (!waitForHistory && Boolean(definitions || (!needsHistory && teamsLoaded))),
    refreshing: currentHistory.refreshing || Boolean(currentCatalog?.refreshing),
    error: currentHistory.error ?? (full ? null : currentCatalog?.error ?? null),
    catalog: currentCatalog?.data,
    catalogError: currentCatalog?.error ?? null,
    refreshCatalog,
    refresh,
  };
}
