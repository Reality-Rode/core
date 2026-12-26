import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { X } from "@/components/icons";
import { ErrorBanner } from "@/components/shell";
import { LegendBar, PaginationBar, StatusBadge } from "@/components/ui";
import {
  pct,
  type InjectionBenchmarkCase,
  type InjectionBenchmarkReport,
} from "@/lib/api";

export type HistoryPoint = {
  run: string;
  tier1: number;
  tier2: number;
  tier3: number;
  routingTop1: number;
  injMicroF1: number;
};

export type MatrixFilter = {
  expected: string;
  actual: string;
} | null;

export type BenchmarkSection = "overview" | "diagnostics" | "cases";

function shortRole(roleId: string): string {
  return roleId.replace(/^role-/, "");
}

export function formatRunLabel(generatedAt: unknown, idx: number): string {
  if (typeof generatedAt === "string" && generatedAt.length >= 16) {
    return generatedAt.slice(5, 16).replace("T", " ");
  }
  return `#${idx + 1}`;
}

function formatVal(val: unknown): string {
  if (val == null) return "null";
  if (typeof val === "string" || typeof val === "number" || typeof val === "boolean") {
    return String(val);
  }
  return JSON.stringify(val);
}

export function InjectionBenchmark({
  report,
  benchError,
  history,
  loaded,
  section,
  matrixFilter,
  onSelectMatrixCell,
  onClearMatrixFilter,
}: {
  report: InjectionBenchmarkReport | null;
  benchError: string | null;
  history: HistoryPoint[];
  loaded: boolean;
  section: BenchmarkSection;
  matrixFilter: MatrixFilter;
  onSelectMatrixCell: (expected: string, actual: string) => void;
  onClearMatrixFilter: () => void;
}) {
  const [tierFilter, setTierFilter] = useState<string>("all");
  const [splitFilter, setSplitFilter] = useState<string>("all");
  const [kindFilter, setKindFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [casePage, setCasePage] = useState(1);
  const [casePageSize, setCasePageSize] = useState(25);

  const tierBarData = useMemo(() => {
    if (!report) return [];
    return ["1", "2", "3"].map((t) => {
      const s = report.tiers[t];
      return {
        tier: `Tier ${t}`,
        Dev: Number(((s?.dev.pass_rate ?? 0) * 100).toFixed(1)),
        Holdout: Number(((s?.holdout.pass_rate ?? 0) * 100).toFixed(1)),
        Overall: Number(((s?.pass_rate ?? 0) * 100).toFixed(1)),
      };
    });
  }, [report]);

  const reliabilityData = useMemo(() => {
    if (!report) return [];
    return report.routing.calibration_bins
      .filter((b) => b.count > 0 && b.accuracy != null)
      .map((b) => ({
        bin: `${b.bin_start.toFixed(1)}-${b.bin_end.toFixed(1)}`,
        confidence: Number((b.avg_confidence * 100).toFixed(1)),
        accuracy: Number(((b.accuracy ?? 0) * 100).toFixed(1)),
        count: b.count,
      }));
  }, [report]);

  const riskCovData = useMemo(() => {
    if (!report) return [];
    return report.routing.risk_coverage_curve.map((p) => ({
      threshold: p.threshold.toFixed(2),
      coverage: Number((p.coverage * 100).toFixed(1)),
      risk: Number((p.risk * 100).toFixed(1)),
      accuracy: Number((p.accuracy * 100).toFixed(1)),
    }));
  }, [report]);

  const filteredCases = useMemo<InjectionBenchmarkCase[]>(() => {
    if (!report) return [];
    return report.cases.filter((c) => {
      if (tierFilter !== "all" && String(c.tier) !== tierFilter) return false;
      if (splitFilter !== "all" && c.split !== splitFilter) return false;
      if (kindFilter !== "all" && c.kind !== kindFilter) return false;
      if (statusFilter === "pass" && !c.passed) return false;
      if (statusFilter === "fail" && c.passed) return false;
      if (matrixFilter) {
        if (c.kind !== "routing") return false;
        const expMatch =
          c.expected === matrixFilter.expected ||
          (Array.isArray(c.expected) && c.expected.includes(matrixFilter.expected));
        if (!expMatch || c.actual !== matrixFilter.actual) return false;
      }
      return true;
    });
  }, [report, tierFilter, splitFilter, kindFilter, statusFilter, matrixFilter]);

  const totalCasePages = Math.max(1, Math.ceil(filteredCases.length / casePageSize));
  const safeCasePage = Math.min(casePage, totalCasePages);
  const pagedCases = useMemo(() => {
    const start = (safeCasePage - 1) * casePageSize;
    return filteredCases.slice(start, start + casePageSize);
  }, [filteredCases, safeCasePage, casePageSize]);

  if (!loaded) {
    return <p className="text-sm text-muted">Loading injection benchmark…</p>;
  }

  if (benchError) {
    return <ErrorBanner title="Injection benchmark error" message={benchError} />;
  }

  if (!report) {
    return (
      <div className="rounded-control border border-dashed border-border bg-surface px-6 py-8 text-center">
        <p className="text-sm font-medium">No injection benchmark report found</p>
        <p className="mt-1 text-xs text-muted">
          Run <code>python -B -m pipeline.export_ui</code> to generate{" "}
          <code>/data/injection_benchmark.json</code>.
        </p>
      </div>
    );
  }

  const roles = report.routing.roles;
  const cm = report.routing.confusion_matrix;
  const dim = roles.length;

  if (section === "overview") {
    return (
      <section className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold tracking-tight">
              Injection &amp; Role-Routing Benchmark Suite
            </h2>
            <p className="text-xs text-muted">
              Schema v{report.schema_version} · {report.total_cases} cases · Holdout{" "}
              {pct(report.holdout_ratio)} · Generated {report.generated_at}
            </p>
          </div>
          <StatusBadge
            status={report.gate.passed ? "passed" : "failed"}
            label={report.gate.passed ? "TIER 1 DEV GATE: PASS" : "TIER 1 DEV GATE: FAIL"}
          />
        </div>

        {/* Tier Cards */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {["1", "2", "3"].map((t) => {
            const s = report.tiers[t];
            return (
              <div key={t} className="rounded-control border border-border bg-surface p-4">
                <p className="text-kicker text-muted">Tier {t} pass rate</p>
                <p className="num mt-1 text-2xl">{pct(s.pass_rate)}</p>
                <p className="mt-1 text-xs text-muted">
                  {s.passed}/{s.total} · dev {s.dev.passed}/{s.dev.total} · holdout{" "}
                  {s.holdout.passed}/{s.holdout.total}
                </p>
              </div>
            );
          })}
          <div className="rounded-control border border-border bg-surface p-4">
            <p className="text-kicker text-muted">Holdout split</p>
            <p className="num mt-1 text-2xl">{pct(report.splits.holdout.pass_rate)}</p>
            <p className="mt-1 text-xs text-muted">
              {report.splits.holdout.passed}/{report.splits.holdout.total} passed (
              {pct(report.holdout_ratio)} of suite)
            </p>
          </div>
        </div>

        {/* Subsystem KPIs */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-control border border-border bg-surface p-3">
            <p className="text-xs text-muted">Injection Micro / Macro F1</p>
            <p className="num mt-1 text-lg">
              {pct(report.injection.micro_f1)} / {pct(report.injection.macro_f1)}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              Exact {pct(report.injection.exact_match_rate)} · Evict miss{" "}
              {pct(report.injection.budget_eviction_miss_rate)}
            </p>
          </div>
          <div className="rounded-control border border-border bg-surface p-3">
            <p className="text-xs text-muted">Routing Top-1 / Top-2</p>
            <p className="num mt-1 text-lg">
              {pct(report.routing.top1_accuracy)} / {pct(report.routing.top2_accuracy)}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              ECE {report.routing.ece.toFixed(3)} · Brier {report.routing.brier.toFixed(3)}
            </p>
          </div>
          <div className="rounded-control border border-border bg-surface p-3">
            <p className="text-xs text-muted">Boundary Catch / False-Block</p>
            <p className="num mt-1 text-lg">
              {pct(report.boundary.violation_catch_rate)} /{" "}
              {pct(report.boundary.benign_false_block_rate)}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              Handoff sanitized {pct(report.boundary.handoff_sanitization_rate)}
            </p>
          </div>
          <div className="rounded-control border border-border bg-surface p-3">
            <p className="text-xs text-muted">Metamorphic INV / DIR</p>
            <p className="num mt-1 text-lg">
              {pct(report.metamorphic.inv_pass_rate)} / {pct(report.metamorphic.dir_pass_rate)}
            </p>
            <p className="mt-0.5 text-xs text-muted">
              Overall {pct(report.metamorphic.overall_pass_rate)} (n=
              {report.metamorphic.n_inv + report.metamorphic.n_dir})
            </p>
          </div>
        </div>

        {/* Tier/Split BarChart & History Regression Trend */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <div className="rounded-control border border-border bg-surface p-4">
            <h3 className="mb-3 text-sm font-medium">Pass Rate by Tier &amp; Split (%)</h3>
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={tierBarData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="currentColor" opacity={0.12} />
                  <XAxis dataKey="tier" tick={{ fontSize: 12 }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="Dev" fill="var(--color-span-model)" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="Holdout" fill="var(--color-span-knowledge)" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="Overall" fill="var(--color-accent)" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="rounded-control border border-border bg-surface p-4">
            <h3 className="mb-3 text-sm font-medium">
              Regression Trend (history.jsonl · {history.length} run{history.length === 1 ? "" : "s"})
            </h3>
            {history.length === 0 ? (
              <p className="py-16 text-center text-xs text-muted">
                No benchmark history recorded in history.jsonl yet.
              </p>
            ) : (
              <div className="h-60 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={history}>
                    <CartesianGrid strokeDasharray="3 3" stroke="currentColor" opacity={0.12} />
                    <XAxis dataKey="run" tick={{ fontSize: 11 }} />
                    <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} />
                    <Tooltip />
                    <Legend />
                    <Line type="monotone" dataKey="tier1" name="Tier 1 %" stroke="var(--color-pass)" strokeWidth={2} dot />
                    <Line type="monotone" dataKey="tier2" name="Tier 2 %" stroke="var(--color-span-model)" strokeWidth={2} dot />
                    <Line type="monotone" dataKey="tier3" name="Tier 3 %" stroke="var(--color-fail)" strokeWidth={2} dot />
                    <Line type="monotone" dataKey="routingTop1" name="Routing Top-1 %" stroke="var(--color-span-knowledge)" strokeWidth={1.5} dot={false} />
                    <Line type="monotone" dataKey="injMicroF1" name="Injection Micro F1 %" stroke="var(--color-accent)" strokeWidth={1.5} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
        </div>
      </section>
    );
  }

  if (section === "diagnostics") {
    return (
      <section className="space-y-6">
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <div className="rounded-control border border-border bg-surface p-4">
            <h3 className="mb-3 text-sm font-medium">
              Routing Reliability Curve (ECE {report.routing.ece.toFixed(3)})
            </h3>
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={reliabilityData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="currentColor" opacity={0.12} />
                  <XAxis dataKey="bin" tick={{ fontSize: 11 }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="accuracy" name="Observed Accuracy %" stroke="var(--color-span-model)" strokeWidth={2} dot />
                  <Line type="monotone" dataKey="confidence" name="Mean Confidence %" stroke="var(--color-muted)" strokeDasharray="4 4" strokeWidth={1.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="rounded-control border border-border bg-surface p-4">
            <h3 className="mb-3 text-sm font-medium">
              Routing Risk-Coverage Curve (Threshold Sweep 0.00–1.00)
            </h3>
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={riskCovData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="currentColor" opacity={0.12} />
                  <XAxis dataKey="threshold" tick={{ fontSize: 11 }} interval={3} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="coverage" name="Coverage %" stroke="var(--color-accent)" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="risk" name="Error Risk %" stroke="var(--color-fail)" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        {/* Dynamic NxN Role Confusion Matrix */}
        <div className="rounded-control border border-border bg-surface p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-medium">
                {dim}×{dim} Role Routing Confusion Matrix
              </h3>
              <p className="text-xs text-muted">
                Rows = Expected role, Columns = Suggested role. Click any non-zero cell to drill into matching cases.
              </p>
            </div>
            <LegendBar
              items={[
                { label: "Diagonal (correct)", colorVar: "var(--color-pass)" },
                { label: "Off-diagonal (misrouted)", colorVar: "var(--color-fail)" },
              ]}
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead className="sticky top-0 bg-surface">
                <tr className="border-b border-border text-muted">
                  <th className="p-2 text-left font-medium">Expected \ Actual</th>
                  {roles.map((r) => (
                    <th key={r} className="p-2 text-center font-medium">
                      {shortRole(r)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {roles.map((expRole) => (
                  <tr key={expRole} className="border-b border-border">
                    <td className="p-2 font-medium text-secondary">{shortRole(expRole)}</td>
                    {roles.map((actRole) => {
                      const count = cm[expRole]?.[actRole] ?? 0;
                      const isDiag = expRole === actRole;
                      const isSelected =
                        matrixFilter?.expected === expRole && matrixFilter?.actual === actRole;
                      return (
                        <td key={actRole} className="p-1 text-center">
                          <button
                            type="button"
                            disabled={count === 0}
                            onClick={() => onSelectMatrixCell(expRole, actRole)}
                            className={`w-full rounded px-2 py-1.5 font-mono transition ${
                              isSelected
                                ? "bg-accent-tint font-semibold text-accent-mid ring-2 ring-accent"
                                : count === 0
                                  ? "cursor-default text-muted opacity-40"
                                  : isDiag
                                    ? "cursor-pointer bg-pass-tint font-semibold text-pass hover:opacity-80"
                                    : "cursor-pointer bg-fail-tint font-semibold text-fail hover:opacity-80"
                            }`}
                          >
                            {count}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-control border border-border bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-medium">
            Per-Case FP / FN Drilldown ({filteredCases.length} of {report.cases.length})
          </h3>
          {matrixFilter ? (
            <button
              type="button"
              onClick={onClearMatrixFilter}
              className="inline-flex items-center gap-1 rounded-full border border-accent/40 bg-accent-tint px-2.5 py-0.5 text-xs font-medium text-accent-mid hover:opacity-85"
            >
              <span>
                {shortRole(matrixFilter.expected)} → {shortRole(matrixFilter.actual)}
              </span>
              <X size={12} />
            </button>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <select
            aria-label="Filter by tier"
            value={tierFilter}
            onChange={(e) => {
              setTierFilter(e.target.value);
              setCasePage(1);
            }}
            className="rounded-control border border-border bg-page px-2 py-1"
          >
            <option value="all">All tiers</option>
            <option value="1">Tier 1</option>
            <option value="2">Tier 2</option>
            <option value="3">Tier 3</option>
          </select>
          <select
            aria-label="Filter by split"
            value={splitFilter}
            onChange={(e) => {
              setSplitFilter(e.target.value);
              setCasePage(1);
            }}
            className="rounded-control border border-border bg-page px-2 py-1"
          >
            <option value="all">All splits</option>
            <option value="dev">dev</option>
            <option value="holdout">holdout</option>
          </select>
          <select
            aria-label="Filter by kind"
            value={kindFilter}
            onChange={(e) => {
              setKindFilter(e.target.value);
              setCasePage(1);
            }}
            className="rounded-control border border-border bg-page px-2 py-1"
          >
            <option value="all">All kinds</option>
            <option value="injection">injection</option>
            <option value="routing">routing</option>
            <option value="alignment">alignment</option>
            <option value="handoff">handoff</option>
            <option value="metamorphic">metamorphic</option>
          </select>
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setCasePage(1);
            }}
            className="rounded-control border border-border bg-page px-2 py-1"
          >
            <option value="all">All status</option>
            <option value="fail">Failed only</option>
            <option value="pass">Passed only</option>
          </select>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="table-mid w-full text-xs">
          <thead className="sticky top-0 bg-surface">
            <tr className="border-b border-border text-left text-muted">
              <th className="py-2 pr-2 font-medium">Case ID</th>
              <th className="py-2 pr-2 font-medium">Tier</th>
              <th className="py-2 pr-2 font-medium">Split</th>
              <th className="py-2 pr-2 font-medium">Kind</th>
              <th className="py-2 pr-2 font-medium">Status</th>
              <th className="py-2 pr-2 font-medium">Conf</th>
              <th className="py-2 font-medium">FP / FN</th>
            </tr>
          </thead>
          <tbody>
            {pagedCases.map((c) => {
              const isOpen = expandedId === c.id;
              return (
                <tr
                  key={c.id}
                  onClick={() => setExpandedId(isOpen ? null : c.id)}
                  className="cursor-pointer border-b border-border hover:bg-page"
                >
                  <td className="py-2 pr-2 font-mono">
                    <div>{c.id}</div>
                    {isOpen ? (
                      <div className="mt-2 space-y-1 rounded bg-page p-2 font-sans text-xs text-secondary">
                        <div>
                          <span className="font-semibold">Expected:</span> {formatVal(c.expected)}
                        </div>
                        <div>
                          <span className="font-semibold">Actual:</span> {formatVal(c.actual)}
                        </div>
                        <div>
                          <span className="font-semibold">FP:</span>{" "}
                          {c.fp.length ? c.fp.join(", ") : "none"}
                        </div>
                        <div>
                          <span className="font-semibold">FN:</span>{" "}
                          {c.fn.length ? c.fn.join(", ") : "none"}
                        </div>
                        <div>
                          <span className="font-semibold">Tags:</span>{" "}
                          {c.tags.length ? c.tags.join(", ") : "none"}
                        </div>
                      </div>
                    ) : null}
                  </td>
                  <td className="py-2 pr-2 align-top">T{c.tier}</td>
                  <td className="py-2 pr-2 align-top">{c.split}</td>
                  <td className="py-2 pr-2 align-top">{c.kind}</td>
                  <td className="py-2 pr-2 align-top">
                    <StatusBadge status={c.passed ? "passed" : "failed"} label={c.passed ? "pass" : "fail"} />
                  </td>
                  <td className="py-2 pr-2 align-top font-mono">{c.confidence.toFixed(2)}</td>
                  <td className="py-2 align-top font-mono text-muted">
                    {c.fp.length} / {c.fn.length}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <PaginationBar
        total={filteredCases.length}
        page={safeCasePage}
        pageSize={casePageSize}
        onPageChange={setCasePage}
        onPageSizeChange={(sz) => {
          setCasePageSize(sz);
          setCasePage(1);
        }}
      />
    </section>
  );
}
