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
import {
  SOURCE_LABELS,
  formatLocalTimestamp,
  traceSessionId,
  traceSource,
  traceTurn,
} from "@/lib/tracePatterns";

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

type MergedSpan = {
  key: string;
  span_id: string;
  phase: string;
  name: string;
  kind: string;
  injected_ids: string[];
  start_time: number | null;
  end_time: number | null;
  durationMs: number | null;
  isError: boolean;
  attributes: Record<string, unknown>;
};

const KNOWN_SPAN_KEYS = new Set([
  "event",
  "name",
  "span_id",
  "kind",
  "injected_ids",
  "start_time",
  "end_time",
  "attributes",
]);

function extractPayload(span: TraceSpan): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const rec = span as Record<string, unknown>;
  if (rec.attributes && typeof rec.attributes === "object" && !Array.isArray(rec.attributes)) {
    Object.assign(out, rec.attributes as Record<string, unknown>);
  }
  for (const [k, v] of Object.entries(rec)) {
    if (!KNOWN_SPAN_KEYS.has(k) && v !== undefined) {
      out[k] = v;
    }
  }
  return out;
}

function mergeSpans(spans: TraceSpan[]): MergedSpan[] {
  type Acc = {
    key: string;
    span_id: string;
    hasStart: boolean;
    hasEnd: boolean;
    firstEvent: string;
    name: string;
    kind: string;
    injectedSet: Set<string>;
    injectedList: string[];
    start_time: number | null;
    end_time: number | null;
    isError: boolean;
    attributes: Record<string, unknown>;
  };

  const ordered: Acc[] = [];
  const byId = new Map<string, Acc>();

  for (let i = 0; i < spans.length; i++) {
    const s = spans[i];
    const sid = (s.span_id ?? "").trim();
    const ev = (s.event ?? "").trim();
    const isStart = ev === "span_start";
    const isEnd = ev === "span_end";
    const payload = extractPayload(s);

    let acc: Acc | undefined = sid ? byId.get(sid) : undefined;
    if (!acc) {
      acc = {
        key: sid ? `sid-${sid}` : `unkeyed-${i}`,
        span_id: sid,
        hasStart: false,
        hasEnd: false,
        firstEvent: ev,
        name: s.name ?? "",
        kind: spanKindOf(s),
        injectedSet: new Set<string>(),
        injectedList: [],
        start_time: null,
        end_time: null,
        isError: false,
        attributes: {},
      };
      ordered.push(acc);
      if (sid) byId.set(sid, acc);
    }

    if (isStart) acc.hasStart = true;
    if (isEnd) acc.hasEnd = true;
    if (!acc.name && s.name) acc.name = s.name;
    if ((!acc.kind || acc.kind === "span") && s.kind) acc.kind = spanKindOf(s);
    for (const id of s.injected_ids ?? []) {
      if (!acc.injectedSet.has(id)) {
        acc.injectedSet.add(id);
        acc.injectedList.push(id);
      }
    }
    if (typeof s.start_time === "number" && Number.isFinite(s.start_time)) {
      acc.start_time = acc.start_time === null ? s.start_time : Math.min(acc.start_time, s.start_time);
    }
    if (typeof s.end_time === "number" && Number.isFinite(s.end_time)) {
      acc.end_time = acc.end_time === null ? s.end_time : Math.max(acc.end_time, s.end_time);
    }
    if (isErrorSpan(s)) acc.isError = true;
    Object.assign(acc.attributes, payload);
  }

  return ordered.map((acc) => {
    let phase = acc.firstEvent || "—";
    if (acc.hasStart && acc.hasEnd) phase = "start → end";
    else if (acc.hasStart) phase = "start only";
    else if (acc.hasEnd) phase = "end only";

    let durationMs: number | null = null;
    if (acc.start_time !== null && acc.end_time !== null && acc.end_time >= acc.start_time) {
      durationMs = (acc.end_time - acc.start_time) * 1000;
    }

    return {
      key: acc.key,
      span_id: acc.span_id,
      phase,
      name: acc.name || "—",
      kind: acc.kind,
      injected_ids: acc.injectedList,
      start_time: acc.start_time,
      end_time: acc.end_time,
      durationMs,
      isError: acc.isError,
      attributes: acc.attributes,
    };
  });
}

function formatDuration(ms: number | null): string {
  if (ms === null) return "—";
  if (ms < 1) return `${ms.toFixed(2)} ms`;
  if (ms < 1000) return `${ms.toFixed(1)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function TraceDetailView({
  trace,
  compact = false,
}: {
  trace: TraceRow;
  compact?: boolean;
}) {
  const [errorsOnly, setErrorsOnly] = useState(false);
  const rawSpans = trace.spans ?? [];
  const mergedSpans = useMemo(() => mergeSpans(rawSpans), [rawSpans]);

  const source = traceSource(trace);
  const sessionId = traceSessionId(trace);
  const turn = traceTurn(trace);

  const kindLegend = useMemo<LegendItem[]>(() => {
    const counts = new Map<string, number>();
    for (const s of mergedSpans) {
      counts.set(s.kind, (counts.get(s.kind) ?? 0) + 1);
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
  }, [mergedSpans]);

  const visibleSpans = useMemo(() => {
    if (!errorsOnly) return mergedSpans;
    return mergedSpans.filter((s) => s.isError);
  }, [mergedSpans, errorsOnly]);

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
              <span className="rounded border border-border bg-page px-2 py-0.5 text-[11px] text-muted">
                {SOURCE_LABELS[source]}
              </span>
              {trace.agent_id ? (
                <span className="rounded border border-border bg-page px-2 py-0.5 text-xs text-secondary">
                  {trace.agent_id}
                </span>
              ) : null}
              {sessionId ? (
                <span className="rounded border border-border bg-page px-2 py-0.5 font-mono text-[11px] text-secondary">
                  {sessionId}
                  {turn != null ? ` · turn ${turn}` : ""}
                </span>
              ) : null}
              {trace.timestamp ? (
                <span className="text-[11px] text-muted">
                  {formatLocalTimestamp(trace.timestamp)}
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

      {mergedSpans.length === 0 ? (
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
                <th className="px-3 py-2 font-medium">Phase</th>
                <th className="px-3 py-2 font-medium">Name</th>
                <th className="px-3 py-2 font-medium">Kind</th>
                <th className="px-3 py-2 font-medium">Duration</th>
                <th className="px-3 py-2 font-medium">Injected IDs</th>
              </tr>
            </thead>
            <tbody>
              {visibleSpans.map((s) => {
                const attrKeys = Object.keys(s.attributes);
                return (
                  <tr
                    key={s.key}
                    className={`border-b border-border align-top last:border-b-0 ${
                      s.isError ? "bg-fail-tint/40" : ""
                    }`}
                  >
                    <td className="whitespace-nowrap px-3 py-2 text-xs font-medium text-fg">
                      {s.phase}
                    </td>
                    <td className="px-3 py-2 text-xs text-secondary">
                      <div>{s.name}</div>
                      {attrKeys.length > 0 ? (
                        <details className="mt-1">
                          <summary className="cursor-pointer text-[11px] text-muted hover:text-secondary">
                            {attrKeys.length} {attrKeys.length === 1 ? "attribute" : "attributes"}
                          </summary>
                          <pre className="mt-1 max-w-md overflow-x-auto rounded border border-border bg-page p-1.5 font-mono text-[11px] text-secondary">
                            {JSON.stringify(s.attributes, null, 2)}
                          </pre>
                        </details>
                      ) : null}
                    </td>
                    <td className="px-3 py-2">
                      <SpanKindBadge kind={s.kind} />
                    </td>
                    <td className="num whitespace-nowrap px-3 py-2 text-xs text-secondary">
                      {formatDuration(s.durationMs)}
                    </td>
                    <td className="px-3 py-2">
                      <ChipList items={s.injected_ids} limit={3} />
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
