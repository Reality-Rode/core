import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import {
  ChipList,
  LegendBar,
  SpanKindBadge,
  StatusBadge,
  spanKindMeta,
  spanKindOf,
  type LegendItem,
} from "@/components/ui";
import { loadTracesResult, type TraceRow, type TraceSpan } from "@/lib/api";

function isErrorSpan(span: TraceSpan): boolean {
  const rec = span as Record<string, unknown>;
  if (rec.passed === false || rec.ok === false || rec.error != null) return true;
  const text = `${span.event ?? ""} ${span.name ?? ""} ${span.kind ?? ""}`.toLowerCase();
  return /error|fail|violation|blocked|denied/.test(text);
}

function traceStatusValue(passed: boolean | undefined): string {
  if (passed === true) return "passed";
  if (passed === false) return "failed";
  return "unknown";
}

export function TraceDetailView({
  trace,
  compact = false,
}: {
  trace: TraceRow;
  compact?: boolean;
}) {
  const [errorsOnly, setErrorsOnly] = useState(false);
  const spans = trace.spans ?? [];

  const kindLegend = useMemo<LegendItem[]>(() => {
    const counts = new Map<string, number>();
    for (const s of spans) {
      const k = spanKindOf(s);
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([kind, count]) => {
        const meta = spanKindMeta(kind);
        return {
          key: kind,
          label: kind,
          colorVar: meta.colorVar,
          icon: meta.Icon,
          count,
        };
      });
  }, [spans]);

  const visibleSpans = useMemo(() => {
    if (!errorsOnly) return spans;
    return spans.filter(isErrorSpan);
  }, [spans, errorsOnly]);

  return (
    <div className="space-y-4">
      <div
        className={`sticky z-10 rounded-control border border-border bg-surface/95 p-3 backdrop-blur-sm ${
          compact ? "top-0" : "top-14"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-semibold text-fg">{trace.id}</span>
              <StatusBadge status={traceStatusValue(trace.passed)} />
              {trace.agent_id ? (
                <span className="rounded border border-border bg-page px-2 py-0.5 text-xs text-secondary">
                  {trace.agent_id}
                </span>
              ) : null}
            </div>
            {trace.task_id ? (
              <p className="mt-1 truncate text-xs text-muted">Task: {trace.task_id}</p>
            ) : null}
            {trace.reason ? (
              <p className="mt-1 text-xs text-secondary">{trace.reason}</p>
            ) : null}
          </div>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-control border border-border bg-page px-2.5 py-1 text-xs text-secondary">
            <input
              type="checkbox"
              checked={errorsOnly}
              onChange={(e) => setErrorsOnly(e.target.checked)}
              className="accent-accent"
            />
            <span>Errors only</span>
          </label>
        </div>
        {kindLegend.length > 0 ? (
          <LegendBar items={kindLegend} className="mt-2.5 border-t border-border pt-2" />
        ) : null}
      </div>

      {spans.length === 0 ? (
        <EmptyState title="No spans" hint="Trace has no span events." />
      ) : visibleSpans.length === 0 ? (
        <EmptyState
          title="No error spans"
          hint="No spans matched error/failure criteria. Turn off Errors only to inspect all spans."
        />
      ) : (
        <div className="overflow-x-auto rounded-control border border-border bg-surface">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-surface">
              <tr className="border-b border-border text-left text-xs text-muted">
                <th className="px-3 py-2 font-medium">Event</th>
                <th className="px-3 py-2 font-medium">Name</th>
                <th className="px-3 py-2 font-medium">Kind</th>
                <th className="px-3 py-2 font-medium">Injected IDs</th>
              </tr>
            </thead>
            <tbody>
              {visibleSpans.map((s, i) => {
                const kind = spanKindOf(s);
                const errSpan = isErrorSpan(s);
                return (
                  <tr
                    key={s.span_id ? `${s.span_id}-${i}` : i}
                    className={`border-b border-border align-top last:border-b-0 ${
                      errSpan ? "bg-fail-tint/40" : ""
                    }`}
                  >
                    <td className="px-3 py-2 text-xs font-medium">{s.event ?? "—"}</td>
                    <td className="px-3 py-2 text-xs text-secondary">{s.name ?? "—"}</td>
                    <td className="px-3 py-2">
                      <SpanKindBadge kind={kind} />
                    </td>
                    <td className="px-3 py-2">
                      <ChipList items={s.injected_ids ?? []} limit={3} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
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

  const otherTraces = allTraces.filter((t) => t.id !== id);

  return (
    <Page title={trace.name || trace.id || "Trace"} lede="Span inspector">
      <ErrorBanner message={error} />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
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
        <TraceDetailView trace={trace} />
        {compareTrace ? <TraceDetailView trace={compareTrace} /> : null}
      </div>
    </Page>
  );
}
