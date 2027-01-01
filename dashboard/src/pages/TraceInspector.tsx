import { roleTestFor } from "@/lib/checkView";
import {definitionKind, definitionName, displayName, timeLabel} from "@/lib/displayNames";
import {RecordType} from "@/components/RecordType";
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
import { activityLink } from "@/lib/featureUse";
import { isAuthoringAvailable, loadTracesResult, type TraceRow, type TraceSpan } from "@/lib/api";
import { useTeamScope } from "@/lib/teamScope";
import { scopedTraceRows } from "@/lib/teamMap";
import {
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
  if (ms === null) return "Unavailable";
  if (ms < 1) return `${ms.toFixed(2)} ms`;
  if (ms < 1000) return `${ms.toFixed(1)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export const activitySource = {live_session:"Recorded work",injector_eval:"Practice check",runtime_span:"System activity"};
export const roleTitle = (id?:string|null) => definitionName(definitionKind(id), id);
export function activityTitle(row:TraceRow) {
  if (row.agent_id==="workflow-complete" || row.task_id==="workflow-complete" || row.id.includes("workflow-complete")) return "Workflow completion marker";
  if (traceSource(row)==="injector_eval") {
    const agent = row.agent_id ?? "";
    const task = row.task_id ?? row.name ?? "";
    const test = roleTestFor(agent,task,row.id);
    const title = test?.[2] ?? (task.startsWith(agent+": ") ? task.slice(agent.length+2) : task);
    return roleTitle(agent)+" · "+displayName({kind:"check",id:row.id,title});
  }
  return displayName({kind:"run",id:row.id,role:row.agent_id,
    title:row.task_id || row.name,timestamp:row.timestamp,attempt:row.turn});
}
const stepName = (name:string) => {
  switch(name) {
    case "role_pack": return "Prepare role instructions";
    case "scope_check": return "Check role limits";
    case "handoff": return "Pass work to the next role";
    default: return displayName({kind:"step",title:name.replaceAll("_"," ")});
  }
};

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
              <RecordType kind={source==="injector_eval"?"check":"run"} compact />
              <StatusBadge status={traceStatusValue(trace.passed)} />
              <span className="rounded border border-border bg-page px-2 py-0.5 text-[11px] text-muted">
                {activitySource[source]}
              </span>
              {trace.agent_id ? (
                <span className="rounded border border-border bg-page px-2 py-0.5 text-xs text-secondary">
                  {roleTitle(trace.agent_id)}
                </span>
              ) : null}
              {sessionId ? (
                <span className="rounded border border-border bg-page px-2 py-0.5 font-mono text-[11px] text-secondary">
                  {turn != null ? `Turn ${turn}` : "Session recorded"}
                </span>
              ) : null}
              {trace.timestamp ? (
                <span className="text-[11px] text-muted">
                  {formatLocalTimestamp(trace.timestamp)}
                </span>
              ) : null}
            </div>
            <p className="mt-3 font-medium">{activityTitle(trace)}</p>
            {mergedSpans.some(s=>s.isError) && <p className="mt-1 text-sm text-fail">Steps with errors · {mergedSpans.filter(s=>s.isError).map(s=>stepName(s.name)).join(", ")}</p>}
            <details className="mt-2 break-words text-xs text-secondary"><summary className="cursor-pointer font-medium text-accent-mid">Technical details</summary>
              <p className="break-all">Activity · {trace.id}</p>
              <p className="break-all">Role · {trace.agent_id ?? "Unknown"} · Session · {sessionId ?? "No link"}</p>
              {trace.reason && <p>{trace.reason}</p>}
              {trace.task_id && <p>{trace.task_id}</p>}
            </details>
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
        <EmptyState title="No steps recorded" hint="The activity record has no step details." />
      ) : visibleSpans.length === 0 ? (
        <EmptyState
          title="No steps with recorded errors"
          hint="Turn off Errors only to inspect all steps."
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
                <th className="px-3 py-2 font-medium">Instructions supplied</th>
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
                      <div>{stepName(s.name)}</div>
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
                      {s.injected_ids.length ? <details><summary className="cursor-pointer">{s.injected_ids.length} supplied</summary><ChipList items={s.injected_ids} limit={3} /></details> : "None recorded"}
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
  const [allTraces, setAllTraces] = useState<TraceRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const { snapshot, scopeQuery, organizationId, groups, preview } = useTeamScope();
  const groupId = searchParams.get("group");
  const workflowId = searchParams.get("flow");
  const allowed = scopedTraceRows(allTraces, snapshot.payload?.sessions ?? [],
    { organizationId, groupId, groups, preview }, workflowId);
  const unique = (key: string | undefined) => {
    const hits = allTraces.filter(row => row.id === key);
    return hits.length === 1 && allowed.includes(hits[0]) ? hits[0] : null;
  };
  const trace = unique(id);
  const compareTrace = compareId ? unique(compareId) : null;
  const activitySearch = activityLink(scopeQuery, searchParams, !preview && isAuthoringAvailable());

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    loadTracesResult(signal).then(({ data: rows, error: err }) => {
      if (signal.aborted) return;
      setAllTraces(rows);
      setError(err);
      setLoaded(true);
    });
    return () => controller.abort();
  }, []);

  const handleCompareChange = (targetId: string) => {
    const next = new URLSearchParams(searchParams);
    if (targetId) {
      next.set("compare", targetId);
    } else {
      next.delete("compare");
    }
    setSearchParams(next);
  };

  if (!loaded || ((groupId || workflowId) && !snapshot.loaded)) {
    return (
      <Page title="Activity">
        <p className="text-sm text-muted">Loading…</p>
      </Page>
    );
  }
  if (!trace) {
    return (
      <Page title="Activity">
        <ErrorBanner message={error} />
        <EmptyState title="Activity unavailable" hint="This reference is missing or ambiguous in the current organization." />
      </Page>
    );
  }

  const otherTraces = allowed.filter((t) => t.id !== id);

  return (
    <Page title={activityTitle(trace)} lede="Steps taken and recorded results">
      <ErrorBanner message={error} />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Link to={`/traces${activitySearch}`} className="text-sm text-accent-mid hover:underline">
          ← Activity history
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
                  {activityTitle(t)} · {timeLabel(t.timestamp)}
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
