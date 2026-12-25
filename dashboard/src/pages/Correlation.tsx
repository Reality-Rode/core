import { useEffect, useState } from "react";
import { ScatterChart, Scatter, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import { EmptyState, Page } from "@/components/shell";
import { loadMetrics, pct, type MetricsFile } from "@/lib/api";
import { useSearchParams } from "react-router-dom";

export function CorrelationPage() {
  const [metrics, setMetrics] = useState<MetricsFile | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [filter, setFilter] = useState("");
  const [searchParams] = useSearchParams();

  useEffect(() => {
    const q = searchParams.get("q") || "";
    setFilter(q);
    loadMetrics().then((data) => {
      setMetrics(data);
      setLoaded(true);
    });
  }, [searchParams]);

  const scatter = metrics?.correlation_scatter ?? [];
  const filtered = scatter.filter((r) => r.task_id.toLowerCase().includes(filter.toLowerCase()));

  return (
    <Page title="Correlation" lede="Eval score vs verified production outcome from exported metrics.">
      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !metrics || scatter.length === 0 ? (
        <EmptyState title="No correlation points" hint="Export UI data after pipeline runs." />
      ) : (
        <div className="space-y-4">
          <p className="text-sm text-secondary">
            Pearson r ={" "}
            {metrics.eval_to_prod_correlation != null
              ? metrics.eval_to_prod_correlation.value.toFixed(2)
              : "—"}{" "}
            · n = {scatter.length}
          </p>

          {filtered.length > 0 && (() => {
            const gaps = filtered.map(r => ({...r, gap: Math.abs(r.eval_score - (r.production_success ? 1 : 0))}));
            const maxGap = gaps.reduce((a,b)=> a.gap > b.gap ? a : b);
            return <div className="text-xs text-amber-600">Largest gap: {maxGap.task_id} (gap {maxGap.gap.toFixed(2)})</div>;
          })()}

          <input
            type="text"
            placeholder="Filter task_id…"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="w-full max-w-xs rounded-control border border-border bg-surface px-3 py-1.5 text-sm"
          />

          {filtered.length > 0 && (
            <div className="h-64 w-full">
              <ResponsiveContainer>
                <ScatterChart>
                  <XAxis type="number" dataKey="eval_score" name="Eval score" />
                  <YAxis type="number" dataKey="production_success" name="Prod success" domain={[0, 1]} />
                  <Tooltip cursor={{ strokeDasharray: "3 3" }} />
                  <Scatter data={filtered.map((r) => ({ ...r, production_success: r.production_success ? 1 : 0 }))} fill="#3b82f6" />
                </ScatterChart>
              </ResponsiveContainer>
            </div>
          )}

          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th className="py-2 font-medium">Task</th>
                <th className="py-2 font-medium">Eval score</th>
                <th className="py-2 font-medium">Production</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((row) => (
                <tr key={row.task_id} className="border-b border-border">
                  <td className="py-2">{row.task_id}</td>
                  <td className="num py-2">{pct(row.eval_score)}</td>
                  <td className={row.production_success ? "text-pass" : "text-fail"}>
                    {row.production_success ? "success" : "fail"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Page>
  );
}
