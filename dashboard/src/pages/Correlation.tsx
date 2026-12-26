import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Legend,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { PaginationBar, StatusBadge } from "@/components/ui";
import { loadMetricsResult, pct, type MetricsFile } from "@/lib/api";

export function CorrelationPage() {
  const [metrics, setMetrics] = useState<MetricsFile | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [searchParams] = useSearchParams();

  useEffect(() => {
    const q = searchParams.get("q") || "";
    setFilter(q);
    setPage(1);
    loadMetricsResult().then(({ data, error: err }) => {
      setMetrics(data);
      setError(err);
      setLoaded(true);
    });
  }, [searchParams]);

  const scatter = metrics?.correlation_scatter ?? [];
  const filtered = useMemo(() => {
    const q = filter.toLowerCase();
    return scatter.filter((r) => {
      return (
        r.task_id.toLowerCase().includes(q) ||
        (r.agent_id ?? "").toLowerCase().includes(q)
      );
    });
  }, [scatter, filter]);

  const { passPoints, failPoints } = useMemo(() => {
    const passPts: Array<(typeof filtered)[number] & { recorded_pass_num: number }> = [];
    const failPts: Array<(typeof filtered)[number] & { recorded_pass_num: number }> = [];
    for (const r of filtered) {
      const passed = r.recorded_pass ?? r.production_success;
      if (passed) {
        passPts.push({ ...r, recorded_pass_num: 1 });
      } else {
        failPts.push({ ...r, recorded_pass_num: 0 });
      }
    }
    return { passPoints: passPts, failPoints: failPts };
  }, [filtered]);

  const safePage = Math.min(page, Math.max(1, Math.ceil(filtered.length / pageSize)));
  const pagedRows = useMemo(() => {
    if (filtered.length <= 25 && pageSize === 25) return filtered;
    const start = (safePage - 1) * pageSize;
    return filtered.slice(start, start + pageSize);
  }, [filtered, safePage, pageSize]);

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
            onChange={(e) => {
              setFilter(e.target.value);
              setPage(1);
            }}
            className="w-full max-w-xs rounded-control border border-border bg-surface px-3 py-1.5 text-sm"
          />

          {filtered.length > 0 && (
            <div className="rounded-control border border-border bg-surface p-4">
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
                    <Legend />
                    <Scatter
                      name="Recorded pass"
                      data={passPoints}
                      fill="var(--color-pass)"
                    />
                    <Scatter
                      name="Recorded fail"
                      data={failPoints}
                      fill="var(--color-fail)"
                    />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          <div className="rounded-control border border-border bg-surface p-4">
            <div className="overflow-x-auto">
              <table className="table-mid w-full text-sm">
                <thead className="sticky top-0 bg-surface">
                  <tr className="border-b border-border text-left text-xs text-muted">
                    <th className="py-2 pr-3 font-medium">Task</th>
                    <th className="py-2 pr-3 font-medium">Agent</th>
                    <th className="py-2 pr-3 font-medium">Source</th>
                    <th className="py-2 pr-3 font-medium">Eval score</th>
                    <th className="py-2 font-medium">Recorded pass</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedRows.map((row, idx) => {
                    const passed = row.recorded_pass ?? row.production_success;
                    const rowKey = row.key ?? `${row.task_id}-${row.agent_id ?? ""}-${idx}`;
                    return (
                      <tr key={rowKey} className="border-b border-border last:border-b-0">
                        <td className="py-2 pr-3">{row.task_id}</td>
                        <td className="py-2 pr-3 text-secondary">{row.agent_id ?? "—"}</td>
                        <td className="py-2 pr-3 text-xs text-muted">{row.source ?? "—"}</td>
                        <td className="num py-2 pr-3">{pct(row.eval_score)}</td>
                        <td className="py-2">
                          <StatusBadge
                            status={passed ? "passed" : "failed"}
                            label={passed ? "recorded pass" : "recorded fail"}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {filtered.length > 25 ? (
              <PaginationBar
                total={filtered.length}
                page={safePage}
                pageSize={pageSize}
                onPageChange={setPage}
                onPageSizeChange={(sz) => {
                  setPageSize(sz);
                  setPage(1);
                }}
              />
            ) : null}
          </div>
        </div>
      )}
    </Page>
  );
}
