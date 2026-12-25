import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, Page } from "@/components/shell";
import { loadTraces, type TraceRow } from "@/lib/api";

export function TracesPage() {
  const [rows, setRows] = useState<TraceRow[] | null>(null);

  useEffect(() => {
    loadTraces().then(setRows);
  }, []);

  return (
    <Page title="Traces" lede="From runtime JSONL spans, not demo traces.">
      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState
          title="No traces"
          hint="Run the hello-world agent or pipeline, then python -m pipeline.export_ui"
        />
      ) : (
        <ul className="space-y-3">
          {rows.map((row) => (
            <li key={row.id} className="rounded-control border border-border bg-surface p-4">
              <Link to={`/traces/${row.id}`} className="font-medium hover:underline text-accent-mid">{row.name || row.id}</Link>
              {row.agent_id && <span className="ml-2 text-xs text-muted">({row.agent_id})</span>}
              <p className="mt-1 text-xs text-muted">{row.spans?.length ?? 0} span events {row.passed !== undefined ? (row.passed ? "hit" : "miss") : ""}</p>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
