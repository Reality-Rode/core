import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import { AppShell } from "@/components/shell";
import { DiffView, LatencyBar, Segmented, useRows } from "@/components/ui";
import { SHOWCASE_TRACE, allRuns, getTrace, type Span, type SpanKind } from "@/lib/data";
import { cn } from "@/lib/cn";
import { duration, money } from "@/lib/format";

type Search = { id?: string };

export const Route = createFileRoute("/traces")({
  validateSearch: (search: Record<string, unknown>): Search => {
    const out: Search = {};
    if (typeof search.id === "string" && search.id) out.id = search.id;
    return out;
  },
  head: () => ({ meta: [{ title: "Traces · Keel" }] }),
  component: TracesPage,
});

const kindDot: Record<SpanKind, string> = {
  model: "bg-span-model",
  tool: "bg-span-tool",
  knowledge: "bg-span-knowledge",
  handoff: "bg-span-handoff",
  agent: "bg-span-agent",
};

function TracesPage() {
  return (
    <AppShell>
      <Traces />
    </AppShell>
  );
}

type Filter = "all" | "silent" | "fail";

function Traces() {
  const search = Route.useSearch();
  const navigate = useNavigate();
  const rows = useRows();
  const [filter, setFilter] = useState<Filter>("all");
  const runs = allRuns().filter(({ item }) => {
    if (filter === "silent") return item.silent;
    if (filter === "fail") return item.verdict === "fail";
    return true;
  });
  const trace = getTrace(search.id ?? SHOWCASE_TRACE) ?? getTrace(SHOWCASE_TRACE);
  const [spanId, setSpanId] = useState(trace?.focusSpanId ?? "");

  const traceId = trace?.id;
  const focusSpan = trace?.focusSpanId;
  useEffect(() => {
    if (focusSpan) setSpanId(focusSpan);
  }, [traceId, focusSpan]);

  const span = trace ? (findSpan(trace.spans, spanId) ?? trace.spans[0]) : undefined;
  const options = useMemo(() => {
    const list = runs.map(({ item }) => item);
    if (trace && !list.some((item) => item.id === trace.id)) {
      const current = allRuns().find(({ item }) => item.id === trace.id);
      if (current) list.unshift(current.item);
    }
    return list;
  }, [runs, trace]);

  if (!trace || !span) {
    return <p className="p-8 text-sm text-secondary">That trace is not in this workspace.</p>;
  }

  return (
    <div className="flex flex-col md:h-full md:overflow-hidden">
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-border px-4 py-3 md:px-6">
        <div className="min-w-0">
          <h1 className="text-xl font-medium tracking-tight">Traces</h1>
          <p className="mt-1 text-sm text-secondary">
            {trace.title} ·{" "}
            <Link to="/agents" search={{ id: trace.agentId }} className="text-accent">
              {trace.agentId}
            </Link>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            label="Trace filter"
            value={filter}
            onChange={setFilter}
            options={[
              { value: "all", label: "All" },
              { value: "silent", label: "Silent" },
              { value: "fail", label: "Failed" },
            ]}
          />
          <label className="block">
            <span className="sr-only">Choose a trace</span>
            <select
              className="h-9 max-w-full rounded-control border border-border bg-surface px-2 text-sm md:max-w-sm"
              value={trace.id}
              onChange={(event) => navigate({ to: "/traces", search: { id: event.target.value } })}
            >
              {options.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.id} · {item.title}
                  {item.silent ? " · silent" : ""}
                </option>
              ))}
            </select>
          </label>
        </div>
      </header>
      <div className={cn("border-b px-4 py-3 md:px-6", trace.silent ? "border-fail bg-fail-tint" : "border-border bg-surface")}>
        {trace.silent ? (
          <p className="mb-2 text-sm font-medium text-fail">
            Silent failure. The agent reported success and verification failed.
          </p>
        ) : (
          <p className="mb-2 text-sm text-secondary">
            Agent reported {trace.selfReported}. Verification {trace.verified === "pass" ? "agrees" : "disagrees"}.
          </p>
        )}
        <ul className="flex flex-wrap gap-2">
          {trace.scorers.map((scorer) => (
            <li
              key={scorer.id}
              className={cn(
                "border px-2 py-1 text-xs",
                scorer.id === "outcome" && "font-medium",
                scorer.pass ? "border-border bg-surface text-secondary" : "border-fail bg-surface text-fail",
              )}
              title={scorer.note}
            >
              {scorer.name}: {scorer.pass ? "Pass" : "Fail"}
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-col md:min-h-0 md:flex-1 md:flex-row md:overflow-hidden">
        <section className="md:h-full md:w-3/5 md:overflow-y-auto md:border-r md:border-border">
          <SpanTree spans={trace.spans} depth={0} selected={span.id} row={rows.row} onSelect={setSpanId} />
        </section>
        <section className="border-t border-border md:h-full md:w-2/5 md:overflow-y-auto md:border-t-0">
          <div className="space-y-5 px-4 py-4 md:px-5">
            <div>
              <p className="text-kicker tracking-wide text-muted uppercase">{span.kind}</p>
              <h2 className="mt-1 text-base font-medium">{span.name}</h2>
              <p className="num mt-1 text-sm text-secondary">
                {duration(span.durationMs)}
                {span.costUsd != null ? ` · ${money(span.costUsd)}` : ""}
                {span.tokens != null ? ` · ${span.tokens} tok` : ""}
                {span.status === "error" ? " · error" : ""}
              </p>
            </div>
            {span.ruleId ? (
              <p className="text-sm">
                Retrieved{" "}
                <Link to="/knowledge" search={{ doc: span.ruleId }} className="num text-accent">
                  {span.ruleId}
                </Link>
                . {span.cited ? "Cited in the final reasoning." : "Not cited in the final reasoning."}
              </p>
            ) : null}
            {span.tool ? (
              <p className="num text-sm text-secondary">
                {span.tool}
                {span.argsPreview ? ` ${span.argsPreview}` : ""}
              </p>
            ) : null}
            <DetailBlock label="Input" text={span.input} />
            <DetailBlock label="Output" text={span.output} />
            {span.latency ? (
              <div>
                <h3 className="mb-2 text-kicker tracking-wide text-muted uppercase">Latency</h3>
                <LatencyBar parts={span.latency} />
              </div>
            ) : null}
            {span.diff ? (
              <div>
                <h3 className="mb-2 text-kicker tracking-wide text-muted uppercase">System of record</h3>
                <DiffView lines={span.diff} />
              </div>
            ) : null}
            <div>
              <h3 className="mb-2 text-kicker tracking-wide text-muted uppercase">Scorer notes</h3>
              <ul className="space-y-2">
                {trace.scorers.map((scorer) => (
                  <li key={scorer.id} className="text-sm">
                    <span className={scorer.pass ? "text-pass" : "text-fail"}>{scorer.pass ? "Pass" : "Fail"}</span>
                    <span className="text-secondary"> · {scorer.name}. {scorer.note}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

function DetailBlock({ label, text }: { label: string; text: string }) {
  return (
    <div>
      <h3 className="mb-2 text-kicker tracking-wide text-muted uppercase">{label}</h3>
      <pre className="num overflow-x-auto border border-border bg-page p-3 text-xs leading-5 whitespace-pre-wrap">
        {text}
      </pre>
    </div>
  );
}

function SpanTree({
  spans,
  depth,
  selected,
  row,
  onSelect,
}: {
  spans: Span[];
  depth: number;
  selected: string;
  row: string;
  onSelect: (id: string) => void;
}) {
  return (
    <ul className={cn(depth > 0 && "ml-3 border-l border-border")}>
      {spans.map((span) => (
        <li key={span.id}>
          <button
            type="button"
            onClick={() => onSelect(span.id)}
            className={cn(
              "flex w-full items-center gap-2 px-3 text-left",
              row,
              selected === span.id ? "bg-accent-tint" : "hover:bg-page",
            )}
          >
            <span className={cn("size-2 shrink-0 rounded-full", kindDot[span.kind])} aria-hidden />
            <span className="min-w-0 flex-1 truncate text-sm">{span.name}</span>
            {span.tokens != null ? (
              <span className="num hidden text-kicker text-muted sm:inline">{span.tokens} tok</span>
            ) : null}
            {span.ruleId ? (
              <span className={cn("hidden text-kicker lg:inline", span.cited === false ? "text-fail" : "text-secondary")}>
                {span.cited === false ? "not cited" : "cited"}
              </span>
            ) : null}
            {span.argsPreview ? (
              <span className="num hidden max-w-36 truncate text-kicker text-muted xl:inline">{span.argsPreview}</span>
            ) : null}
            <span className="num text-kicker text-secondary">{duration(span.durationMs)}</span>
            <span className={cn("size-1.5 rounded-full", span.status === "ok" ? "bg-pass" : "bg-fail")} aria-hidden />
          </button>
          {span.children ? (
            <SpanTree spans={span.children} depth={depth + 1} selected={selected} row={row} onSelect={onSelect} />
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function findSpan(spans: Span[], id: string): Span | undefined {
  for (const span of spans) {
    if (span.id === id) return span;
    if (span.children) {
      const found = findSpan(span.children, id);
      if (found) return found;
    }
  }
  return undefined;
}
