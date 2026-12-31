import { useEffect, useState } from "react";
import { orgDataUrl } from "@/lib/api";
import { tokenUse, type UsageData, type WorkItem } from "@/lib/projectBoard";
import { linkClass } from "./shared";

// Loaded when a feature is opened, never by the board poll.
export function TokenUse({ feature, items, noItems }: { feature: string; items: WorkItem[] | null; noItems: boolean }) {
  const [state, setState] = useState<{ data?: UsageData; error?: boolean }>({});
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setState({});
    fetch(orgDataUrl("/data/usage.json"), { cache: "no-store", signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (!Array.isArray(data?.rows) || !Array.isArray(data.missing)) throw new Error("Invalid usage report");
        if (!controller.signal.aborted) setState({ data });
      })
      .catch(() => { if (!controller.signal.aborted) setState({ error: true }); });
    return () => controller.abort();
  }, [feature, attempt]);

  const use = state.data && items ? tokenUse(items, state.data) : null;
  return <section aria-labelledby="token-use" className="rounded-control border border-border bg-surface p-4">
    <h2 id="token-use" className="text-sm font-semibold">Token use</h2>
    <div role="status" className="mt-1 text-sm text-secondary">
      {state.error || noItems
        ? <p>Token use is unavailable. {state.error && <button type="button" className={linkClass} onClick={() => setAttempt(value => value + 1)}>Retry</button>}</p>
        : !use ? <p>Loading token use…</p>
        : !("total" in use) ? <p>Not recorded</p>
        : <>
          <p className="text-lg font-semibold tabular-nums text-fg">{use.total.toLocaleString("en-US")} tokens</p>
          {use.partial && <p>Partial. Recorded for {use.recorded} of {use.pieces} sessions and runs{use.recorded === use.pieces ? ", with some turns missing" : ""}.</p>}
        </>}
    </div>
  </section>;
}
