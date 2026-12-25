import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { InjectionBenchmark } from "@/components/InjectionBenchmark";
import { EmptyState, Page } from "@/components/shell";
import { loadEvals, type EvalRow } from "@/lib/api";

export function EvalsPage() {
  const [rows, setRows] = useState<EvalRow[] | null>(null);

  useEffect(() => {
    loadEvals().then(setRows);
  }, []);

  return (
    <Page title="Evals" lede="Harness runs and Injection & Role-Routing Benchmark Suite from the pipeline export.">
      <div className="space-y-10">
        <InjectionBenchmark />

        <section>
          <h2 className="mb-3 text-base font-semibold tracking-tight">Harness Policy &amp; Role Runs</h2>
          {rows == null ? (
            <p className="text-sm text-muted">Loading…</p>
          ) : rows.length === 0 ? (
            <EmptyState title="No evals" hint="Run the pipeline, then python -m pipeline.export_ui" />
          ) : (
            (() => {
              const tasks = Array.from(new Set(rows.map((r) => r.task_id))).sort();
              const faults = Array.from(new Set(rows.flatMap((r) => r.faults?.length ? r.faults : ["none"]))).sort();
              const matrix: Record<string, Record<string, string>> = {};
              rows.forEach((row) => {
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
                        <th key={f} className="py-2 font-medium">{f}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {tasks.map((task) => (
                      <tr key={task} className="border-b border-border">
                        <td className="py-2"><Link to={`/correlation?q=${encodeURIComponent(task)}`}>{task}</Link></td>
                        {faults.map((f) => (
                          <td key={f} className={`py-2 ${matrix[task]?.[f] === "pass" ? "text-pass" : matrix[task]?.[f] === "fail" ? "text-fail" : ""}`}>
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
