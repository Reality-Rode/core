import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  formatRunLabel,
  InjectionBenchmark,
  type HistoryPoint,
  type MatrixFilter,
} from "@/components/InjectionBenchmark";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { PaginationBar, StatusBadge, SubTabs } from "@/components/ui";
import {
  isInjectionBenchmarkError,
  loadEvalsResult,
  loadHistoryResult,
  loadInjectionBenchmarkResult,
  pct,
  type EvalRow,
  type InjectionBenchmarkReport,
} from "@/lib/api";

type EvalsTab = "overview" | "diagnostics" | "cases" | "matrix";
const VALID_TABS: EvalsTab[] = ["overview", "diagnostics", "cases", "matrix"];

export function EvalsPage() {
  const [rows, setRows] = useState<EvalRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<InjectionBenchmarkReport | null>(null);
  const [benchError, setBenchError] = useState<string | null>(null);
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [benchLoaded, setBenchLoaded] = useState(false);
  const [matrixPage, setMatrixPage] = useState(1);
  const [matrixPageSize, setMatrixPageSize] = useState(25);

  const [searchParams, setSearchParams] = useSearchParams();
  const query = searchParams.get("q") ?? "";
  const rawTab = searchParams.get("tab") as EvalsTab | null;
  const activeTab: EvalsTab =
    rawTab && VALID_TABS.includes(rawTab) ? rawTab : query ? "matrix" : "overview";

  const expectedParam = searchParams.get("expected");
  const actualParam = searchParams.get("actual");
  const matrixFilter: MatrixFilter =
    expectedParam && actualParam ? { expected: expectedParam, actual: actualParam } : null;

  useEffect(() => {
    Promise.all([
      loadEvalsResult(),
      loadInjectionBenchmarkResult(),
      loadHistoryResult(),
    ]).then(([evalRes, benchRes, histRes]) => {
      setRows(evalRes.data);
      setError(evalRes.error);

      if (benchRes.error) {
        setBenchError(benchRes.error);
        setReport(null);
      } else if (isInjectionBenchmarkError(benchRes.data)) {
        setBenchError(benchRes.data.error);
        setReport(null);
      } else {
        setBenchError(null);
        setReport(benchRes.data);
      }

      if (histRes.data) {
        const pts: HistoryPoint[] = [];
        const lines = histRes.data.trim().split("\n");
        lines.forEach((line, idx) => {
          try {
            const obj = JSON.parse(line);
            const ib = obj?.injection_benchmark;
            if (ib && typeof ib.tier1_pass_rate === "number") {
              pts.push({
                run: formatRunLabel(obj?.generated_at, idx),
                tier1: Number((ib.tier1_pass_rate * 100).toFixed(1)),
                tier2: Number(((ib.tier2_pass_rate ?? 0) * 100).toFixed(1)),
                tier3: Number(((ib.tier3_pass_rate ?? 0) * 100).toFixed(1)),
                routingTop1: Number(((ib.routing_top1 ?? 0) * 100).toFixed(1)),
                injMicroF1: Number(((ib.injection_micro_f1 ?? 0) * 100).toFixed(1)),
              });
            }
          } catch {
            // skip malformed lines
          }
        });
        setHistory(pts);
      }
      setBenchLoaded(true);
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

  const handleTabChange = (tabId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", tabId);
    setSearchParams(next);
  };

  const handleQueryChange = (val: string) => {
    const next = new URLSearchParams(searchParams);
    if (val) {
      next.set("q", val);
    } else {
      next.delete("q");
    }
    setMatrixPage(1);
    setSearchParams(next);
  };

  const handleSelectMatrixCell = (expected: string, actual: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", "cases");
    next.set("expected", expected);
    next.set("actual", actual);
    setSearchParams(next);
  };

  const handleClearMatrixFilter = () => {
    const next = new URLSearchParams(searchParams);
    next.delete("expected");
    next.delete("actual");
    setSearchParams(next);
  };

  const harnessStats = useMemo(() => {
    if (!rows || rows.length === 0) return { passed: 0, total: 0 };
    const passed = rows.filter((r) => r.passed).length;
    return { passed, total: rows.length };
  }, [rows]);

  const matrixData = useMemo(() => {
    if (!filteredRows) return { tasks: [] as string[], faults: [] as string[], cells: {} as Record<string, Record<string, string>> };
    const tasks = Array.from(new Set(filteredRows.map((r) => r.task_id))).sort();
    const faults = Array.from(
      new Set(filteredRows.flatMap((r) => (r.faults?.length ? r.faults : ["none"]))),
    ).sort();
    const cells: Record<string, Record<string, string>> = {};
    filteredRows.forEach((row) => {
      const fs = row.faults?.length ? row.faults : ["none"];
      fs.forEach((f) => {
        if (!cells[row.task_id]) cells[row.task_id] = {};
        cells[row.task_id][f] = row.passed ? "pass" : "fail";
      });
    });
    return { tasks, faults, cells };
  }, [filteredRows]);

  const totalMatrixPages = Math.max(1, Math.ceil(matrixData.tasks.length / matrixPageSize));
  const safeMatrixPage = Math.min(matrixPage, totalMatrixPages);
  const pagedTasks = useMemo(() => {
    const start = (safeMatrixPage - 1) * matrixPageSize;
    return matrixData.tasks.slice(start, start + matrixPageSize);
  }, [matrixData.tasks, safeMatrixPage, matrixPageSize]);

  return (
    <Page
      title="Evals"
      lede="Harness runs and Injection & Role-Routing Benchmark Suite from the pipeline export."
    >
      <ErrorBanner message={error} />

      {/* Sticky KPI strip + SubTabs */}
      <div className="sticky top-14 z-10 mb-6 rounded-control border border-border bg-surface/95 px-4 pt-3 backdrop-blur-sm">
        <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
          {report ? (
            <>
              <StatusBadge
                status={report.gate.passed ? "passed" : "failed"}
                label={report.gate.passed ? "T1 Gate: PASS" : "T1 Gate: FAIL"}
              />
              <span className="num text-secondary">
                T1 <strong>{pct(report.tiers["1"]?.pass_rate)}</strong>
              </span>
              <span className="num text-secondary">
                T2 <strong>{pct(report.tiers["2"]?.pass_rate)}</strong>
              </span>
              <span className="num text-secondary">
                T3 <strong>{pct(report.tiers["3"]?.pass_rate)}</strong>
              </span>
              <span className="num text-muted">
                Holdout {pct(report.splits.holdout.pass_rate)}
              </span>
            </>
          ) : (
            <span className="text-muted">
              {benchLoaded ? "Benchmark unavailable" : "Loading benchmark…"}
            </span>
          )}
          <span className="num ml-auto text-muted">
            Harness {harnessStats.passed}/{harnessStats.total} passed
          </span>
        </div>

        <SubTabs
          ariaLabel="Evals views"
          active={activeTab}
          onChange={handleTabChange}
          tabs={[
            { id: "overview", label: "Overview" },
            { id: "diagnostics", label: "Diagnostics" },
            { id: "cases", label: "Benchmark Cases", count: report?.cases.length },
            { id: "matrix", label: "Harness Matrix", count: matrixData.tasks.length },
          ]}
        />
      </div>

      {activeTab !== "matrix" ? (
        <InjectionBenchmark
          report={report}
          benchError={benchError}
          history={history}
          loaded={benchLoaded}
          section={activeTab}
          matrixFilter={matrixFilter}
          onSelectMatrixCell={handleSelectMatrixCell}
          onClearMatrixFilter={handleClearMatrixFilter}
        />
      ) : (
        <section className="rounded-control border border-border bg-surface p-4">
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
                className="w-64 rounded-control border border-border bg-page px-3 py-1 text-sm"
              />
              {query ? (
                <button
                  type="button"
                  onClick={() => handleQueryChange("")}
                  className="rounded-control border border-border px-2.5 py-1 text-xs text-secondary hover:bg-page"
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
            <>
              <div className="overflow-x-auto">
                <table className="table-mid w-full text-sm">
                  <thead className="sticky top-0 bg-surface">
                    <tr className="border-b border-border text-left text-xs text-muted">
                      <th className="py-2 pr-3 font-medium">Task</th>
                      {matrixData.faults.map((f) => (
                        <th key={f} className="py-2 pr-3 font-medium">
                          {f}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pagedTasks.map((task) => (
                      <tr key={task} className="border-b border-border">
                        <td className="py-2 pr-3">
                          <Link
                            to={`/correlation?q=${encodeURIComponent(task)}`}
                            className="text-accent-mid hover:underline"
                          >
                            {task}
                          </Link>
                        </td>
                        {matrixData.faults.map((f) => {
                          const val = matrixData.cells[task]?.[f];
                          return (
                            <td key={f} className="py-2 pr-3">
                              {val ? (
                                <StatusBadge status={val === "pass" ? "passed" : "failed"} label={val} />
                              ) : (
                                <span className="text-muted">—</span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <PaginationBar
                total={matrixData.tasks.length}
                page={safeMatrixPage}
                pageSize={matrixPageSize}
                onPageChange={setMatrixPage}
                onPageSizeChange={(sz) => {
                  setMatrixPageSize(sz);
                  setMatrixPage(1);
                }}
              />
            </>
          )}
        </section>
      )}
    </Page>
  );
}
