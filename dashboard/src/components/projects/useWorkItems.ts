import { useEffect, useState } from "react";
import type { WorkItem } from "@/lib/projectBoard";

// Reads one list when it is opened and again only when the board's version changes.
export function useWorkItems(organization: string, query: string, version: string) {
  const [state, setState] = useState<{ query: string; items: WorkItem[] | null; error: boolean }>(
    { query, items: null, error: false });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState(previous => previous.query === query ? { ...previous, error: false } : { query, items: null, error: false });
    fetch(`/api/orgs/${encodeURIComponent(organization)}/projects/items?${query}`, { cache: "no-store", signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const reply = await response.json();
        if (!Array.isArray(reply?.items)) throw new Error("Invalid list");
        if (!controller.signal.aborted) setState({ query, items: reply.items, error: false });
      })
      .catch(() => {
        if (!controller.signal.aborted) setState(previous => ({ ...previous, error: true }));
      });
    return () => controller.abort();
  }, [organization, query, version, attempt]);
  const current = state.query === query ? state : { items: null, error: false };
  return { items: current.items, error: current.error, retry: () => setAttempt(value => value + 1) };
}
