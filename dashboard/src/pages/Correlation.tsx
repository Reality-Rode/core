import { useSavedNames } from "@/lib/teamScope";
import {scoreAgreement,independentScore} from "@/lib/scoreAgreement";
import {RecordType} from "@/components/RecordType";
import {definitionKind,definitionName,displayName} from "@/lib/displayNames";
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
  useSavedNames();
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
    const controller = new AbortController();
    const { signal } = controller;
    loadMetricsResult(signal).then(({ data, error: err }) => {
      if (signal.aborted) return;
      setMetrics(data);
      setError(err);
      setLoaded(true);
    });
    return () => controller.abort();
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

  const agreement=scoreAgreement(scatter);
  const jobs=metrics?.job_outcomes;
  return (
    <Page
      title="Score analysis"
      lede="Do scores agree with recorded checks, and do they predict independently observed results?"
    >
      <ErrorBanner message={error} />
      {loaded && metrics && <section className="mb-5 rounded-xl border border-border bg-surface p-5">
        <RecordType kind="evidence" compact/>
        <h2 className="my-2 text-lg font-semibold">Do higher scores go with better job outcomes?</h2>
        <p>{independentScore(jobs?.paired ?? 0,jobs?.correlation)}</p>
        <p className="mt-1 text-sm text-secondary">{jobs?.paired ?? 0} jobs have both a score and an independent observation. A positive correlation means higher scores tend to accompany successful outcomes. It cannot prove what caused them.</p>
      </section>}

      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !metrics || scatter.length === 0 ? (
        <EmptyState title="No score comparisons available" hint="Scores and recorded results must both be available." />
      ) : (
        <div className="space-y-4">
          <h2 className="text-lg font-semibold">Do scores agree with recorded checks?</h2>
          <p className="text-sm text-secondary">{agreement === "identical" ?
            "Every score matches the recorded pass or fail value exactly. Comparing these values tells us nothing about whether a job achieved its goal." :
            agreement === "constant" ? "There is too little variation to estimate a relationship." :
            agreement === "incomplete" ? "Some scores or results are missing." :
            "These records combine role checks and recorded runs. They measure agreement with the recorded result only."}</p>
          <p className="text-sm">Showing {filtered.length} of {scatter.length} records</p>
          <input aria-label="Filter records by task or role"
            type="text"
            placeholder="Filter by task or role…"
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setPage(1);
            }}
            className="w-full max-w-xs rounded-control border border-border bg-surface px-3 py-1.5 text-sm"
          />

          <details className="rounded-lg border border-border bg-surface p-4">
            <summary className="cursor-pointer font-medium">Technical details and chart</summary>
            <p className="my-2 text-sm">Pearson r across all {scatter.length} records · {metrics.eval_to_prod_correlation?.value?.toFixed(2) ?? "Unavailable"}</p>
            {filtered.length>0 && <p className="text-sm">Largest absolute difference in the selection · {filtered.reduce((max,r)=>Math.max(max,Math.abs(r.eval_score-Number(r.recorded_pass ?? r.production_success))),0).toFixed(2)}</p>}
          {filtered.length > 0 && (
            <div className="rounded-control border border-border bg-surface p-4">
              <div className="h-64 w-full">
                <ResponsiveContainer>
                  <ScatterChart>
                    <XAxis type="number" dataKey="eval_score" name="Score" />
                    <YAxis
                      type="number"
                      dataKey="recorded_pass_num"
                      name="Recorded pass"
                      domain={[0, 1]}
                    />
                    <Tooltip
                      cursor={{ strokeDasharray: "3 3" }}
                      itemStyle={{ color: "var(--rr-chart-tooltip-ink, #000)" }}
                      contentStyle={{
                        backgroundColor: "var(--rr-chart-tooltip-surface, #fff)",
                        borderColor: "var(--rr-chart-tooltip-border, #ccc)",
                      }}
                    />
                    <Legend />
                    <Scatter
                      name="Recorded pass"
                      data={passPoints}
                      fill="var(--color-pass)"
                    />
                    <Scatter
                      name="Recorded fail" shape="cross"
                      data={failPoints}
                      fill="var(--color-fail)"
                    />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}

          </details>
          <div className="rounded-control border border-border bg-surface p-4">
            <div className="overflow-x-auto">
              <table className="table-mid w-full text-sm">
                <thead className="sticky top-0 bg-surface">
                  <tr className="border-b border-border text-left text-xs text-muted">
                    <th className="py-2 pr-3 font-medium">Task</th>
                    <th className="py-2 pr-3 font-medium">Role or rule</th>
                    <th className="py-2 pr-3 font-medium">Source</th>
                    <th className="py-2 pr-3 font-medium">Score</th>
                    <th className="py-2 font-medium">Recorded pass</th>
                  </tr>
                </thead>
                <tbody>
                  {pagedRows.map((row, idx) => {
                    const passed = row.recorded_pass ?? row.production_success;
                    const rowKey = row.key ?? `${row.task_id}-${row.agent_id ?? ""}-${idx}`;
                    return (
                      <tr key={rowKey} className="border-b border-border last:border-b-0">
                        <td className="py-2 pr-3">{displayName({kind:"task",title:row.task_id})}</td>
                        <td className="py-2 pr-3 text-secondary">{definitionName(definitionKind(row.agent_id),row.agent_id)}</td>
                        <td className="py-2 pr-3 text-xs text-muted"><RecordType kind={row.source==="live_run"?"run":row.source==="role_eval"?"check":"other"} compact/></td>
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
