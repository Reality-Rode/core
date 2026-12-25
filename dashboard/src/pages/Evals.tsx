import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { InjectionBenchmark } from "@/components/InjectionBenchmark";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { loadEvalsResult, type EvalRow } from "@/lib/api";

export function EvalsPage() {
  const [rows, setRows] = useState<EvalRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const query = searchParams.get("q") ?? "";

  useEffect(() => {
    loadEvalsResult().then(({ data, error: err }) => {
      setRows(data);
      setError(err);
    });
  }, []);

  const filteredRows = useMemo(() => {
    if (!rows) return null;
    const q = query.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (r) =>
        r.task_id.toLowerCase().includes(q) ||
        r.agent_id.toLowerCase().includes(q) ||
        (r.faults ?? []).some((f) => f.toLowerCase().includes(q)),
    );
  }, [rows, query]);

  const handleQueryChange = (val: string) => {
    const next = new URLSearchParams(searchParams);
    if (val) {
      next.set("q", val);
    } else {
      next.delete("q");
    }
    setSearchParams(next);
  };

  return (
    <Page
      title="Evals"
      lede="Harness runs and Injection & Role-Routing Benchmark Suite from the pipeline export."
    >
      <ErrorBanner message={error} />

      <div className="space-y-10">
        <InjectionBenchmark />

        <section>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-semibold tracking-tight">
              Harness Policy &amp; Role Runs
            </h2>
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={query}
                onChange={(e) => handleQueryChange(e.target.value)}
                placeholder="Filter task, agent, or fault…"
                className="w-64 rounded-control border border-border bg-surface px-3 py-1 text-sm"
              />
              {query ? (
                <button
                  type="button"
                  onClick={() => handleQueryChange("")}
                  className="rounded-control border border-border px-2.5 py-1 text-xs text-secondary hover:bg-surface"
                >
                  Clear
                </button>
              ) : null}
            </div>
          </div>

          {filteredRows == null ? (
            <p className="text-sm text-muted">Loading…</p>
          ) : filteredRows.length === 0 ? (
            <EmptyState
              title={query ? "No matching evals" : "No evals"}
              hint={
                query
                  ? `No eval rows matched "${query}".`
                  : "Run the pipeline, then python -m pipeline.export_ui"
              }
            />
          ) : (
            (() => {
              const tasks = Array.from(new Set(filteredRows.map((r) => r.task_id))).sort();
              const faults = Array.from(
                new Set(filteredRows.flatMap((r) => (r.faults?.length ? r.faults : ["none"]))),
              ).sort();
              const matrix: Record<string, Record<string, string>> = {};
              filteredRows.forEach((row) => {
                const fs = row.faults?.length ? row.faults : ["none"];
                fs.forEach((f) => {
                  if (!matrix[row.task_id]) matrix[row.task_id] = {};
                  matrix[row.task_id][f] = row.passed ? "pass" : "fail";
                });
              });
              return (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-left text-muted">
                      <th className="py-2 font-medium">Task</th>
                      {faults.map((f) => (
                        <th key={f} className="py-2 font-medium">
                          {f}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {tasks.map((task) => (
                      <tr key={task} className="border-b border-border">
                        <td className="py-2">
                          <Link to={`/correlation?q=${encodeURIComponent(task)}`}>{task}</Link>
                        </td>
                        {faults.map((f) => (
                          <td
                            key={f}
                            className={`py-2 ${
                              matrix[task]?.[f] === "pass"
                                ? "text-pass"
                                : matrix[task]?.[f] === "fail"
                                  ? "text-fail"
                                  : ""
                            }`}
                          >
                            {matrix[task]?.[f] ?? "—"}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              );
            })()
          )}
        </section>
      </div>
    </Page>
  );
}
