import { useSavedNames } from "@/lib/teamScope";
import {entryName, entryCount, entryStatus} from "./Agents";
import { RecordType, typeClass } from "@/components/RecordType";
import {ResultDetails} from "@/components/ResultDetails";
import {toCheckView} from "@/lib/checkView";
import {displayName,timeLabel} from "@/lib/displayNames";
import type {CheckView} from "@/lib/api";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { PaginationBar, StatusBadge, SubTabs } from "@/components/ui";
import {
  loadAgentsResult,
  loadEvalsResult,
  loadTracesResult,
  pct,
  type AgentRow,
  type EvalRow,
  type TraceRow,
} from "@/lib/api";

type AgentTab = "evals" | "traces";

export function AgentDetailPage() {
  useSavedNames();
  const [selected,select]=useState<CheckView|null>(null);
  const { id } = useParams<{ id: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const [agent, setAgent] = useState<AgentRow | null>(null);
  const [evals, setEvals] = useState<EvalRow[]>([]);
  const [traces, setTraces] = useState<TraceRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [evalPage, setEvalPage] = useState(1);
  const [evalPageSize, setEvalPageSize] = useState(25);
  const [tracePage, setTracePage] = useState(1);
  const [tracePageSize, setTracePageSize] = useState(25);

  const rawTab = searchParams.get("tab");
  const activeTab: AgentTab = rawTab === "traces" ? "traces" : "evals";

  const setTab = (tabId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", tabId);
    setSearchParams(next);
  };

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([loadAgentsResult(signal), loadEvalsResult(signal), loadTracesResult(signal)]).then(
      ([agentsRes, evalsRes, tracesRes]) => {
        if (signal.aborted) return;
        const found = agentsRes.data.find((a) => a.id === id) || null;
        setAgent(found);
        setEvals(evalsRes.data.filter((e) => e.agent_id === id && e.source !== "completion"));
        setTraces(tracesRes.data.filter((t) => t.agent_id === id));
        const errs = [agentsRes.error, evalsRes.error, tracesRes.error].filter(Boolean);
        setError(errs.length > 0 ? errs.join("; ") : null);
        setLoaded(true);
      },
    );
    return () => controller.abort();
  }, [id]);

  const safeEvalPage = Math.min(evalPage, Math.max(1, Math.ceil(evals.length / evalPageSize)));
  const pagedEvals = useMemo(() => {
    const start = (safeEvalPage - 1) * evalPageSize;
    return evals.slice(start, start + evalPageSize);
  }, [evals, safeEvalPage, evalPageSize]);

  const safeTracePage = Math.min(tracePage, Math.max(1, Math.ceil(traces.length / tracePageSize)));
  const pagedTraces = useMemo(() => {
    const start = (safeTracePage - 1) * tracePageSize;
    return traces.slice(start, start + tracePageSize);
  }, [traces, safeTracePage, tracePageSize]);

  if (!loaded) {
    return (
      <Page title="Roles and rules">
        <p className="text-sm text-muted">Loading…</p>
      </Page>
    );
  }
  if (!agent) {
    return (
      <Page title="Roles and rules">
        <ErrorBanner message={error} />
        <EmptyState title="Entry unavailable" hint="Check whether this record belongs to the selected organization." />
      </Page>
    );
  }

  return (
    <Page title={entryName(agent)} lede={agent.category==="role"?"A responsibility assigned during work.":agent.category==="policy"?"A rule that governs how work is done.":"A system component used during work."}>
      <ErrorBanner message={error} />

      <div className={"mb-4 flex flex-wrap items-center justify-between gap-3 bg-surface p-4 rounded-control border-l-4 border-l-[var(--rr-edge)] "+typeClass(agent.category ?? "system")}>
        <Link to="/agents" className="text-sm text-accent-mid hover:underline">
          ← Roles and rules
        </Link>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <RecordType kind={agent.category ?? "system"}/>
          <StatusBadge status={entryStatus(agent)} />
          {agent.latest_live_at && <span>{timeLabel(agent.latest_live_at)}</span>}
        </div>
      </div>

      <p className="mb-3 text-sm">Live passes · {entryCount(agent.live_counts)}　 Practice passes · {entryCount(agent.practice_counts)}</p>
      <details className="mb-5 text-sm text-secondary"><summary className="cursor-pointer">Technical details</summary>
        <code className="break-all">{agent.id}</code>
        {agent.verified_success_rate!=null && <p>Legacy mixed pass rate · {pct(agent.verified_success_rate)} across {agent.n ?? "unknown"} records</p>}
      </details>
      <SubTabs
        ariaLabel="Agent detail views"
        active={activeTab}
        onChange={setTab}
        className="mb-4"
        tabs={[
          { id: "evals", label: "Results", count: evals.length },
          { id: "traces", label: "Activity", count: traces.length },
        ]}
      />

      {activeTab === "evals" ? (
        evals.length === 0 ? (
          <EmptyState title="No results for this entry" hint="No matching records in this snapshot." />
        ) : (
          <div className="rounded-control border border-border bg-surface p-4">
            <div className="overflow-x-auto">
              <table className="rr-entry-list table-mid w-full text-sm">
                <thead className="sticky top-0 bg-surface">
                  <tr className="border-b border-border text-left text-xs text-muted">
                    <th className="py-2 pr-3 font-medium">Task</th>
                    <th className="py-2 pr-3 font-medium">Result</th>
                    <th className="py-2 font-medium">Source</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedEvals.map((row,i)=>{
                    const item=toCheckView(row,"eval");
                    return <tr key={i} className="border-b border-border">
                      <td className="py-3 pr-3">
                        {row.record_ref ? <Link className="text-accent-mid underline" to={"/evals?tab=matrix&"+new URLSearchParams({source:row.source ?? "unknown",result:row.record_ref})}>{item.title}</Link>
                        : <button className="text-left text-accent-mid underline" onClick={()=>select(item)}>{item.title}</button>}
                        {item.occurredAt && <div className="mt-1 text-xs text-secondary">{timeLabel(item.occurredAt)}</div>}
                      </td>
                      <td><StatusBadge status={row.passed?"passed":"failed"}/></td>
                      <td>{row.source==="live_run"?"Recorded run":row.source==="role_check"?"Practice check":"Other record"}</td>
                    </tr>;
                  })}
                </tbody>
              </table>
            </div>
            <PaginationBar
              total={evals.length}
              page={safeEvalPage}
              pageSize={evalPageSize}
              onPageChange={setEvalPage}
              onPageSizeChange={(sz) => {
                setEvalPageSize(sz);
                setEvalPage(1);
              }}
            />
          </div>
        )
      ) : traces.length === 0 ? (
        <EmptyState title="No traces for this agent" hint="No matching records in this snapshot." />
      ) : (
        <div className="rounded-control border border-border bg-surface p-4">
          <ul className="space-y-2.5">
            {pagedTraces.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-border bg-page px-3.5 py-2.5">
                <div className="min-w-0">
                  <Link
                    to={`/traces/${encodeURIComponent(row.id)}`}
                    className="font-medium text-accent-mid hover:underline"
                  >
                    {displayName({title:row.task_id ?? row.name,id:row.id,kind:"run",timestamp:row.timestamp})}
                  </Link>
                  <p className="mt-0.5 text-xs text-muted">{row.spans?.length ?? 0} steps</p>
                </div>
                <StatusBadge status={row.passed === true ? "passed" : row.passed === false ? "failed" : "unknown"} />
              </li>
            ))}
          </ul>
          <PaginationBar
            total={traces.length}
            page={safeTracePage}
            pageSize={tracePageSize}
            onPageChange={setTracePage}
            onPageSizeChange={(sz) => {
              setTracePageSize(sz);
              setTracePage(1);
            }}
          />
        </div>
      )}
      <ResultDetails item={selected} onClose={()=>select(null)}/>
    </Page>
  );
}
