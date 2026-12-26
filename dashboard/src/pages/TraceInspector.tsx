import { useEffect, useState } from "react";
import { useParams, Link, useSearchParams } from "react-router-dom";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { loadTracesResult, type TraceRow, type TraceSpan } from "@/lib/api";

function SpanTable({ spans }: { spans: TraceSpan[] }) {
  if (spans.length === 0) {
    return <EmptyState title="No spans" hint="Trace has no span events." />;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-muted">
            <th className="py-2 pr-3 font-medium">Event</th>
            <th className="py-2 pr-3 font-medium">Name</th>
            <th className="py-2 pr-3 font-medium">Kind</th>
            <th className="py-2 font-medium">Injected IDs</th>
          </tr>
        </thead>
        <tbody>
          {spans.map((s, i) => (
            <tr key={s.span_id ? `${s.span_id}-${i}` : i} className="border-b border-border align-top">
              <td className="py-2 pr-3">{s.event ?? "—"}</td>
              <td className="py-2 pr-3 text-secondary">{s.name ?? "—"}</td>
              <td className="num py-2 pr-3 text-xs text-muted">{s.kind ?? "—"}</td>
              <td className="py-2 text-xs text-secondary">
                {s.injected_ids && s.injected_ids.length > 0 ? s.injected_ids.join(", ") : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function TraceInspectorPage() {
  const { id } = useParams<{ id: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const compareId = searchParams.get("compare");
  const [trace, setTrace] = useState<TraceRow | null>(null);
  const [compareTrace, setCompareTrace] = useState<TraceRow | null>(null);
  const [allTraces, setAllTraces] = useState<TraceRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    loadTracesResult().then(({ data: rows, error: err }) => {
      setAllTraces(rows);
      setError(err);
      const found = rows.find((t) => t.id === id) || null;
      setTrace(found);
      const comp = compareId ? rows.find((t) => t.id === compareId) || null : null;
      setCompareTrace(comp);
      setLoaded(true);
    });
  }, [id, compareId]);

  const handleCompareChange = (targetId: string) => {
    const next = new URLSearchParams(searchParams);
    if (targetId) {
      next.set("compare", targetId);
    } else {
      next.delete("compare");
    }
    setSearchParams(next);
  };

  if (!loaded) {
    return (
      <Page title="Trace">
        <p className="text-sm text-muted">Loading…</p>
      </Page>
    );
  }
  if (!trace) {
    return (
      <Page title="Trace">
        <ErrorBanner message={error} />
        <EmptyState title="Trace not found" hint="Check traces.json export." />
      </Page>
    );
  }

  const spans = trace.spans ?? [];
  const otherTraces = allTraces.filter((t) => t.id !== id);

  return (
    <Page title={trace.name || trace.id || "Trace"} lede="Span inspector">
      <ErrorBanner message={error} />

      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <Link to="/traces" className="text-sm text-accent-mid hover:underline">
          ← Back to Traces
        </Link>

        {otherTraces.length > 0 && (
          <div className="flex items-center gap-2">
            <select
              aria-label="Compare trace"
              value={compareId ?? ""}
              onChange={(e) => handleCompareChange(e.target.value)}
              className="rounded-control border border-border bg-surface px-2.5 py-1 text-sm"
            >
              <option value="">Compare with…</option>
              {otherTraces.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.id}
                </option>
              ))}
            </select>
            {compareId ? (
              <button
                type="button"
                onClick={() => handleCompareChange("")}
                className="rounded-control border border-border px-2.5 py-1 text-xs text-secondary hover:bg-surface"
              >
                Clear
              </button>
            ) : null}
          </div>
        )}
      </div>

      <div className={compareTrace ? "grid grid-cols-1 gap-6 xl:grid-cols-2" : ""}>
        <div>
          <h3 className="mb-2 text-sm font-medium">{trace.id}</h3>
          <SpanTable spans={spans} />
        </div>
        {compareTrace && (
          <div>
            <h3 className="mb-2 text-sm font-medium">{compareTrace.id}</h3>
            <SpanTable spans={compareTrace.spans ?? []} />
          </div>
        )}
      </div>
    </Page>
  );
}
