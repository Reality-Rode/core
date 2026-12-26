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
    Promise.all([loadAgentsResult(), loadEvalsResult(), loadTracesResult()]).then(
      ([agentsRes, evalsRes, tracesRes]) => {
        const found = agentsRes.data.find((a) => a.id === id) || null;
        setAgent(found);
        setEvals(evalsRes.data.filter((e) => e.agent_id === id));
        setTraces(tracesRes.data.filter((t) => t.agent_id === id));
        const errs = [agentsRes.error, evalsRes.error, tracesRes.error].filter(Boolean);
        setError(errs.length > 0 ? errs.join("; ") : null);
        setLoaded(true);
      },
    );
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
      <Page title="Agent">
        <p className="text-sm text-muted">Loading…</p>
      </Page>
    );
  }
  if (!agent) {
    return (
      <Page title="Agent">
        <ErrorBanner message={error} />
        <EmptyState title="Agent not found" hint="Check agents.json export." />
      </Page>
    );
  }

  return (
    <Page title={agent.name || agent.id} lede={`Detail for ${agent.id}`}>
      <ErrorBanner message={error} />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Link to="/agents" className="text-sm text-accent-mid hover:underline">
          ← Back to Agents
        </Link>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {agent.category ? (
            <span className="rounded border border-border bg-surface px-2 py-0.5 text-secondary">
              category: {agent.category}
            </span>
          ) : null}
          <StatusBadge status={agent.status ?? "no-live-run"} />
          {agent.last_run_at ? (
            <span className="num text-muted">last run {agent.last_run_at}</span>
          ) : null}
        </div>
      </div>

      <SubTabs
        ariaLabel="Agent detail views"
        active={activeTab}
        onChange={setTab}
        className="mb-4"
        tabs={[
          { id: "evals", label: "Evals", count: evals.length },
          { id: "traces", label: "Traces", count: traces.length },
        ]}
      />

      {activeTab === "evals" ? (
        evals.length === 0 ? (
          <EmptyState title="No evals for this agent" hint="Run pipeline export." />
        ) : (
          <div className="rounded-control border border-border bg-surface p-4">
            <div className="overflow-x-auto">
              <table className="table-mid w-full text-sm">
                <thead className="sticky top-0 bg-surface">
                  <tr className="border-b border-border text-left text-xs text-muted">
                    <th className="py-2 pr-3 font-medium">Task</th>
                    <th className="py-2 pr-3 font-medium">Passed</th>
                    <th className="py-2 pr-3 font-medium">Score</th>
                    <th className="py-2 font-medium">Faults</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedEvals.map((row, i) => (
                    <tr key={`${row.task_id}-${i}`} className="border-b border-border last:border-b-0">
                      <td className="py-2 pr-3">{row.task_id}</td>
                      <td className="py-2 pr-3">
                        <StatusBadge status={row.passed ? "passed" : "failed"} label={row.passed ? "pass" : "fail"} />
                      </td>
                      <td className="num py-2 pr-3">{pct(row.score, 0)}</td>
                      <td className="py-2 text-muted">{row.faults?.join(", ") || "—"}</td>
                    </tr>
                  ))}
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
        <EmptyState title="No traces for this agent" hint="Run pipeline export." />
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
                    {row.name || row.id}
                  </Link>
                  <p className="mt-0.5 text-xs text-muted">{row.spans?.length ?? 0} span events</p>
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
    </Page>
  );
}
