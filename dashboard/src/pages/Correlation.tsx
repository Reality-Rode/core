import { useEffect, useState } from "react";
import { ScatterChart, Scatter, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { loadMetricsResult, pct, type MetricsFile } from "@/lib/api";
import { useSearchParams } from "react-router-dom";

export function CorrelationPage() {
  const [metrics, setMetrics] = useState<MetricsFile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [filter, setFilter] = useState("");
  const [searchParams] = useSearchParams();

  useEffect(() => {
    const q = searchParams.get("q") || "";
    setFilter(q);
    loadMetricsResult().then(({ data, error: err }) => {
      setMetrics(data);
      setError(err);
      setLoaded(true);
    });
  }, [searchParams]);

  const scatter = metrics?.correlation_scatter ?? [];
  const filtered = scatter.filter((r) => {
    const q = filter.toLowerCase();
    return (
      r.task_id.toLowerCase().includes(q) ||
      (r.agent_id ?? "").toLowerCase().includes(q)
    );
  });

  return (
    <Page
      title="Correlation"
      lede="Eval score vs recorded pass across role evals and live runs."
    >
      <ErrorBanner message={error} />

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
              : "— (unavailable / zero variance)"}{" "}
            · n = {scatter.length}
          </p>

          {filtered.length > 0 &&
            (() => {
              const gaps = filtered.map((r) => {
                const passed = r.recorded_pass ?? r.production_success;
                return { ...r, gap: Math.abs(r.eval_score - (passed ? 1 : 0)) };
              });
              const maxGap = gaps.reduce((a, b) => (a.gap > b.gap ? a : b));
              return (
                <div className="text-xs text-warn">
                  Largest gap: {maxGap.task_id} (gap {maxGap.gap.toFixed(2)})
                </div>
              );
            })()}

          <input
            type="text"
            placeholder="Filter task or agent…"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="w-full max-w-xs rounded-control border border-border bg-surface px-3 py-1.5 text-sm"
          />

          {filtered.length > 0 && (
            <div className="h-64 w-full">
              <ResponsiveContainer>
                <ScatterChart>
                  <XAxis type="number" dataKey="eval_score" name="Eval score" />
                  <YAxis
                    type="number"
                    dataKey="recorded_pass_num"
                    name="Recorded pass"
                    domain={[0, 1]}
                  />
                  <Tooltip cursor={{ strokeDasharray: "3 3" }} />
                  <Scatter
                    name="Recorded pass"
                    data={filtered.map((r) => {
                      const passed = r.recorded_pass ?? r.production_success;
                      return { ...r, recorded_pass_num: passed ? 1 : 0 };
                    })}
                    fill="#3b82f6"
                  />
                </ScatterChart>
              </ResponsiveContainer>
            </div>
          )}

          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted">
                <th className="py-2 font-medium">Task</th>
                <th className="py-2 font-medium">Agent</th>
                <th className="py-2 font-medium">Source</th>
                <th className="py-2 font-medium">Eval score</th>
                <th className="py-2 font-medium">Recorded pass</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((row, idx) => {
                const passed = row.recorded_pass ?? row.production_success;
                const rowKey = row.key ?? `${row.task_id}-${row.agent_id ?? ""}-${idx}`;
                return (
                  <tr key={rowKey} className="border-b border-border">
                    <td className="py-2">{row.task_id}</td>
                    <td className="py-2 text-secondary">{row.agent_id ?? "—"}</td>
                    <td className="py-2 text-xs text-muted">{row.source ?? "—"}</td>
                    <td className="num py-2">{pct(row.eval_score)}</td>
                    <td className={passed ? "text-pass" : "text-fail"}>
                      {passed ? "recorded pass" : "recorded fail"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Page>
  );
}
