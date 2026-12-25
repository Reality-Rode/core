import { useEffect, useState } from "react";
import { useParams, Link, useSearchParams } from "react-router-dom";
import { EmptyState, Page } from "@/components/shell";
import { loadTraces, type TraceRow } from "@/lib/api";

export function TraceInspectorPage() {
  const { id } = useParams<{ id: string }>();
  const [searchParams] = useSearchParams();
  const compareId = searchParams.get("compare");
  const [trace, setTrace] = useState<TraceRow | null>(null);
  const [compareTrace, setCompareTrace] = useState<TraceRow | null>(null);
  const [allTraces, setAllTraces] = useState<TraceRow[]>([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    loadTraces().then((rows) => {
      setAllTraces(rows);
      const found = rows.find((t) => t.id === id) || null;
      setTrace(found);
      const comp = compareId ? rows.find((t) => t.id === compareId) || null : null;
      setCompareTrace(comp);
      setLoaded(true);
    });
  }, [id, compareId]);

  if (!loaded) {
    return <Page title="Trace"><p className="text-sm text-muted">Loading…</p></Page>;
  }
  if (!trace) {
    return <Page title="Trace"><EmptyState title="Trace not found" hint="Check traces.json export." /></Page>;
  }

  const spans = trace?.spans ?? [];
  const otherTraces = allTraces.filter(t => t.id !== id);

  return (
    <Page title={trace?.name || trace?.id || "Trace"} lede="Span inspector">
      <div className="mb-6">
        <Link to="/traces" className="text-sm text-accent-mid hover:underline">← Back to Traces</Link>
      </div>

      {!compareId && otherTraces.length > 0 && (
        <div className="mb-4">
          <select onChange={(e) => { if (e.target.value) window.location.search = `?compare=${e.target.value}`; }} className="text-sm border border-border rounded px-2 py-1">
            <option value="">Compare with…</option>
            {otherTraces.map(t => <option key={t.id} value={t.id}>{t.id}</option>)}
          </select>
        </div>
      )}

      <div className={compareTrace ? "grid grid-cols-2 gap-6" : ""}>
        <div>
          <h3 className="text-sm font-medium mb-2">{trace?.id}</h3>
          {spans.length === 0 ? <EmptyState title="No spans" hint="Trace has no span events." /> : (
            <table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-muted"><th className="py-2 font-medium">Event</th><th className="py-2 font-medium">Name</th></tr></thead><tbody>{spans.map((s, i) => <tr key={i} className="border-b border-border"><td className="py-2">{s.event ?? "—"}</td><td className="py-2 text-secondary">{s.name ?? "—"}</td></tr>)}</tbody></table>
          )}
        </div>
        {compareTrace && (
          <div>
            <h3 className="text-sm font-medium mb-2">{compareTrace.id}</h3>
            {(compareTrace.spans ?? []).length === 0 ? <EmptyState title="No spans" hint="" /> : (
              <table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-muted"><th className="py-2 font-medium">Event</th><th className="py-2 font-medium">Name</th></tr></thead><tbody>{(compareTrace.spans ?? []).map((s, i) => <tr key={i} className="border-b border-border"><td className="py-2">{s.event ?? "—"}</td><td className="py-2 text-secondary">{s.name ?? "—"}</td></tr>)}</tbody></table>
            )}
          </div>
        )}
      </div>
    </Page>
  );
}
