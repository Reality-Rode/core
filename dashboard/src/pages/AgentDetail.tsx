import { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { EmptyState, Page } from "@/components/shell";
import { loadAgents, loadEvals, loadTraces, pct, type AgentRow, type EvalRow, type TraceRow } from "@/lib/api";

export function AgentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [agent, setAgent] = useState<AgentRow | null>(null);
  const [evals, setEvals] = useState<EvalRow[]>([]);
  const [traces, setTraces] = useState<TraceRow[]>([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    Promise.all([loadAgents(), loadEvals(), loadTraces()]).then(([agents, evalsData, tracesData]) => {
      const found = agents.find((a) => a.id === id) || null;
      setAgent(found);
      setEvals(evalsData.filter((e) => e.agent_id === id));
      setTraces(tracesData.filter((t) => t.agent_id === id));
      setLoaded(true);
    });
  }, [id]);

  if (!loaded) {
    return <Page title="Agent"><p className="text-sm text-muted">Loading…</p></Page>;
  }
  if (!agent) {
    return <Page title="Agent"><EmptyState title="Agent not found" hint="Check agents.json export." /></Page>;
  }

  return (
    <Page title={agent.name || agent.id} lede={`Detail for ${agent.id}`}>
      <div className="mb-6">
        <Link to="/agents" className="text-sm text-accent-mid hover:underline">← Back to Agents</Link>
      </div>

      <h2 className="text-lg font-medium mb-2">Evals</h2>
      {evals.length === 0 ? (
        <EmptyState title="No evals for this agent" hint="Run pipeline export." />
      ) : (
        <table className="w-full text-sm mb-8">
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
                <td className={row.passed ? "text-pass" : "text-fail"}>{row.passed ? "pass" : "fail"}</td>
                <td className="num py-2">{pct(row.score, 0)}</td>
                <td className="py-2 text-muted">{row.faults?.join(", ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2 className="text-lg font-medium mb-2">Traces</h2>
      {traces.length === 0 ? (
        <EmptyState title="No traces for this agent" hint="Run pipeline export." />
      ) : (
        <ul className="space-y-3">
          {traces.map((row) => (
            <li key={row.id} className="rounded-control border border-border bg-surface p-4">
              <Link to={`/traces/${row.id}`} className="font-medium hover:underline">{row.name || row.id}</Link>
              <p className="mt-1 text-xs text-muted">{row.spans?.length ?? 0} span events</p>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
