import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, Page } from "@/components/shell";
import { loadAgents, pct, type AgentRow } from "@/lib/api";

export function AgentsPage() {
  const [rows, setRows] = useState<AgentRow[] | null>(null);

  useEffect(() => {
    loadAgents().then(setRows);
  }, []);

  return (
    <Page title="Agents" lede="Derived from eval runs. No mock fleet.">
      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No agents" hint="Run the pipeline export after evals exist." />
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-muted">
              <th className="py-2 font-medium">Id</th>
              <th className="py-2 font-medium">Last task</th>
              <th className="py-2 font-medium">Verified</th>
              <th className="py-2 font-medium">n</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className="border-b border-border">
                <td className="py-2 font-medium">
                  <Link to={`/agents/${row.id}`} className="hover:underline text-accent-mid">{row.name || row.id}</Link>
                </td>
                <td className="py-2 text-secondary">{row.last_task ?? "—"}</td>
                <td className="num py-2">
                  {row.verified_success_rate != null ? pct(row.verified_success_rate) : "—"}
                </td>
                <td className="num py-2">{row.n ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Page>
  );
}
