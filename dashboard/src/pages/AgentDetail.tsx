import { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import {
  loadAgentsResult,
  loadEvalsResult,
  loadTracesResult,
  pct,
  type AgentRow,
  type EvalRow,
  type TraceRow,
} from "@/lib/api";

function statusBadgeClass(status: string | undefined): string {
  if (status === "passed") return "bg-pass-tint text-pass";
  if (status === "failed") return "bg-fail-tint text-fail";
  return "bg-page text-muted border border-border";
}

export function AgentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [agent, setAgent] = useState<AgentRow | null>(null);
  const [evals, setEvals] = useState<EvalRow[]>([]);
  const [traces, setTraces] = useState<TraceRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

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

      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <Link to="/agents" className="text-sm text-accent-mid hover:underline">
          ← Back to Agents
        </Link>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {agent.category ? (
            <span className="rounded border border-border bg-surface px-2 py-0.5 text-secondary">
              category: {agent.category}
            </span>
          ) : null}
          <span
            className={`rounded px-2 py-0.5 font-medium ${statusBadgeClass(agent.status)}`}
          >
            {agent.status ?? "no-live-run"}
          </span>
          {agent.last_run_at ? (
            <span className="num text-muted">last run {agent.last_run_at}</span>
          ) : null}
        </div>
      </div>

      <h2 className="mb-2 text-lg font-medium">Evals</h2>
      {evals.length === 0 ? (
        <EmptyState title="No evals for this agent" hint="Run pipeline export." />
      ) : (
        <table className="mb-8 w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-muted">
              <th className="py-2 font-medium">Task</th>
              <th className="py-2 font-medium">Passed</th>
              <th className="py-2 font-medium">Score</th>
              <th className="py-2 font-medium">Faults</th>
            </tr>
          </thead>
          <tbody>
            {evals.map((row, i) => (
              <tr key={`${row.task_id}-${i}`} className="border-b border-border">
                <td className="py-2">{row.task_id}</td>
                <td className={row.passed ? "text-pass" : "text-fail"}>
                  {row.passed ? "pass" : "fail"}
                </td>
                <td className="num py-2">{pct(row.score, 0)}</td>
                <td className="py-2 text-muted">{row.faults?.join(", ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2 className="mb-2 text-lg font-medium">Traces</h2>
      {traces.length === 0 ? (
        <EmptyState title="No traces for this agent" hint="Run pipeline export." />
      ) : (
        <ul className="space-y-3">
          {traces.map((row) => (
            <li key={row.id} className="rounded-control border border-border bg-surface p-4">
              <Link
                to={`/traces/${encodeURIComponent(row.id)}`}
                className="font-medium hover:underline"
              >
                {row.name || row.id}
              </Link>
              <p className="mt-1 text-xs text-muted">{row.spans?.length ?? 0} span events</p>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
