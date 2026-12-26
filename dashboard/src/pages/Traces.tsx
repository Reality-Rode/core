import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { loadTracesResult, type TraceRow } from "@/lib/api";

export function TracesPage() {
  const [rows, setRows] = useState<TraceRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadTracesResult().then(({ data, error: err }) => {
      setRows(data);
      setError(err);
    });
  }, []);

  return (
    <Page title="Traces" lede="Role-injection and live-run spans exported from the pipeline.">
      <ErrorBanner message={error} />

      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState
          title="No traces"
          hint="Record a role turn or run python -B -m pipeline.export_ui to populate traces.json."
        />
      ) : (
        <ul className="space-y-3">
          {rows.map((row) => (
            <li key={row.id} className="rounded-control border border-border bg-surface p-4">
              <Link
                to={`/traces/${encodeURIComponent(row.id)}`}
                className="font-medium text-accent-mid hover:underline"
              >
                {row.name || row.id}
              </Link>
              {row.agent_id ? (
                <span className="ml-2 text-xs text-muted">({row.agent_id})</span>
              ) : null}
              <p className="mt-1 text-xs text-muted">
                {row.spans?.length ?? 0} span events{" "}
                {row.passed !== undefined ? (row.passed ? "· pass" : "· fail") : ""}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
