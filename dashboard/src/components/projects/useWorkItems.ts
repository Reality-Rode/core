import { useEffect, useState } from "react";
import { READING_MS, type Reading, type WorkItem } from "@/lib/projectBoard";
import { noPreviews, readPreviews, type Previews } from "@/lib/showcase";

// Reads one list when it is opened and again only when the board's version changes.
export function useWorkItems(organization: string, query: string, version: string) {
  const [state, setState] = useState<{ query: string; items: WorkItem[] | null; previews: Previews; error: boolean }>(
    { query, items: null, previews: noPreviews, error: false });
  const [attempt, setAttempt] = useState(0);
  const [reading, setReading] = useState<Reading | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setState(previous => previous.query === query ? { ...previous, error: false } : { query, items: null, previews: noPreviews, error: false });
    let timer: ReturnType<typeof setTimeout> | undefined;
    setReading(null);
    const load = () => void fetch(`/api/orgs/${encodeURIComponent(organization)}/projects/items?${query}`, { cache: "no-store", signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const reply = await response.json();
        if (controller.signal.aborted) return;
        if (reply?.reading) {
          setReading(reply.reading);
          // A hidden tab waits and asks once it is shown again.
          const again = () => { if (document.visibilityState === "visible") load(); else timer = setTimeout(again, READING_MS); };
          timer = setTimeout(again, READING_MS);
          return;
        }
        if (!Array.isArray(reply?.items)) throw new Error("Invalid list");
        setState({ query, items: reply.items, previews: readPreviews(reply), error: false });
      })
      .catch(() => {
        if (!controller.signal.aborted) setState(previous => ({ ...previous, error: true }));
      });
    load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [organization, query, version, attempt]);
  const current = state.query === query ? state : { items: null, previews: noPreviews, error: false };
  return { items: current.items, previews: current.previews, error: current.error, reading, retry: () => setAttempt(value => value + 1) };
}
