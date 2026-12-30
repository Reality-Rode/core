import { useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { RecordType, typeClass } from "@/components/RecordType";
import { ResultDetails } from "@/components/ResultDetails";
import { EmptyState, ErrorBanner } from "@/components/shell";
import { PaginationBar, StatusBadge } from "@/components/ui";
import type { InjectionBenchmarkCase, InjectionBenchmarkReport } from "@/lib/api";
import { benchmarkGroups, benchmarkTiers, matrixCases, percentOrNull, summarizeBenchmark } from "@/lib/benchmarkSummary";
import { searchChecks } from "@/lib/checkLists";
import { toCheckView } from "@/lib/checkView";
import { displayName, timeLabel } from "@/lib/displayNames";

export type HistoryPoint = {
  run: string;
  tier1: number | null;
  tier2: number | null;
  tier3: number | null;
  routingTop1: number | null;
  injMicroF1: number | null;
};

export type MatrixFilter = { expected: string; actual: string } | null;
export type BenchmarkSection = "overview" | "diagnostics" | "cases";
type Kind = InjectionBenchmarkCase["kind"];

export function formatRunLabel(generatedAt: unknown, idx: number): string {
  if (typeof generatedAt === "string" && Number.isFinite(Date.parse(generatedAt))) {
    return timeLabel(generatedAt);
  }
  return `Run ${idx + 1} · Time unavailable`;
}

const metricPercent = (value: unknown) => {
  const result = percentOrNull(value);
  return result === null ? "Unavailable" : `${result.toFixed(1)}%`;
};
const metricNumber = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value) ? value.toFixed(3) : "Unavailable";
const countLabel = ({ passed, total }: { passed: number; total: number }) =>
  total ? `${passed} of ${total} passed` : "No cases";
const matrixLabel = (role: string) =>
  role === "unknown" ? "Unknown" : displayName({ kind: "role", role });
const buttonStyle = "rr-focus min-h-10 rounded-control border border-border px-3 py-1.5 text-sm font-medium hover:bg-page";
const controlStyle = "rr-focus min-h-10 max-w-full rounded-control border border-border bg-surface px-2 py-1 text-sm";
const panelStyle = "min-w-0 rounded-control border border-border bg-surface p-4";
const tooltipStyle = {
  backgroundColor: "var(--rr-chart-tooltip-surface, #fff)",
  borderColor: "var(--rr-chart-tooltip-border, #ccc)",
};

type Props = {
  report: InjectionBenchmarkReport | null;
  benchError: string | null;
  history: HistoryPoint[];
  loaded: boolean;
  section: BenchmarkSection;
  matrixFilter: MatrixFilter;
  onSelectMatrixCell: (expected: string, actual: string) => void;
  onClearMatrixFilter: () => void;
  onOpenCase?: (id: string, row: InjectionBenchmarkCase) => void;
  onBrowseCases?: (kind: Kind | undefined, failedOnly: boolean) => void;
  caseParams?: URLSearchParams;
  onCaseParamChange?: (updates: Record<string, string | null>) => void;
  historyError?: string | null;
};

export function InjectionBenchmark({
  report, benchError, history, loaded, section, matrixFilter, onSelectMatrixCell,
  onClearMatrixFilter, onOpenCase, onBrowseCases, caseParams, onCaseParamChange, historyError,
}: Props) {
  const [localParams, setLocalParams] = useState(() => new URLSearchParams());
  const [inlineCase, setInlineCase] = useState<InjectionBenchmarkCase | null>(null);
  const params = caseParams ?? localParams;
  const change = (updates: Record<string, string | null>) => {
    if (onCaseParamChange) {
      onCaseParamChange(updates);
      return;
    }
    const next = new URLSearchParams(localParams);
    for (const [key, value] of Object.entries(updates)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setLocalParams(next);
  };

  if (!loaded) return <p role="status" className="text-sm text-muted">Loading benchmark scenarios…</p>;
  if (benchError) return <ErrorBanner title="Benchmark scenarios could not be loaded" message={benchError} />;
  if (!report) return <EmptyState title="Benchmark scenarios are unavailable" hint="A benchmark report is needed to show scenario results." />;

  const summary = summarizeBenchmark(report.cases);
  const roles = report.routing.roles;
  const matrix = report.routing.confusion_matrix;
  const matrixCount = (expected: string, actual: string) => matrix[expected]?.[actual];
  const hasMatrixCell = (expected: string, actual: string) => {
    const count = matrixCount(expected, actual);
    return typeof count === "number" && count > 0 && matrixCases(report.cases, expected, actual).length === count;
  };

  if (section === "overview") {
    return (
      <section className="space-y-4" aria-labelledby="benchmark-heading">
        <div className={`${typeClass("benchmark")} rounded-xl border border-l-4 border-[var(--rr-edge)] bg-surface p-4 sm:p-5`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <RecordType kind="benchmark" />
            {summary.required.total > 0 && (
              <StatusBadge status={report.gate.passed ? "passed" : "failed"}
                label={report.gate.passed ? "Requirement met" : "Requirement unmet"} />
            )}
          </div>
          <h2 id="benchmark-heading" className="mt-3 text-lg font-semibold">Benchmark scenarios</h2>
          <p className="mt-1 text-sm text-secondary">How does the system behave on repeatable tests of roles, instructions, and handoffs?</p>
          <dl className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {([
              ["Required basic development cases", summary.required],
              ["All cases", summary.all],
              ["Development cases", summary.development],
              ["Reserved cases", summary.reserved],
            ] as const).map(([label, count]) => (
              <div key={label} className="rounded-control border border-border bg-page px-3 py-3">
                <dt className="text-sm text-secondary">{label}</dt>
                <dd className="mt-1 text-base font-semibold">{countLabel(count)}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 text-sm text-secondary">The automated requirement applies only to the basic development cases.</p>
          {onBrowseCases && <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" className={buttonStyle} onClick={() => onBrowseCases(undefined, false)}>Browse all scenarios</button>
            <button type="button" className={buttonStyle} onClick={() => onBrowseCases(undefined, true)}>Browse failed scenarios</button>
          </div>}
        </div>
        <section className={panelStyle} aria-labelledby="scenario-groups">
          <h3 id="scenario-groups" className="font-semibold">What the scenarios test</h3>
          <ul className="mt-2 divide-y divide-border">
            {summary.behaviors.map((stats) => (
              <li key={stats.kind} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3">
                <div>
                  <p className="text-sm font-medium">{benchmarkGroups[stats.kind]}</p>
                  <p className="mt-0.5 text-sm text-secondary">{countLabel(stats)}</p>
                </div>
                {onBrowseCases && stats.total > 0 && <div className="flex flex-wrap gap-2">
                  <button type="button" className={buttonStyle} aria-label={`See all cases for ${benchmarkGroups[stats.kind]}`}
                    onClick={() => onBrowseCases(stats.kind, false)}>See cases</button>
                  {stats.total > stats.passed && <button type="button" className={buttonStyle}
                    aria-label={`See failures for ${benchmarkGroups[stats.kind]}`}
                    onClick={() => onBrowseCases(stats.kind, true)}>{stats.total - stats.passed} failed</button>}
                </div>}
              </li>
            ))}
          </ul>
        </section>
      </section>
    );
  }

  if (section === "diagnostics") {
    const rate = (split?: { total: number; pass_rate: number }) => split?.total ? percentOrNull(split.pass_rate) : null;
    const tierData = summary.tiers.map(({ tier }) => ({
      tier: benchmarkTiers[tier],
      development: rate(report.tiers[tier]?.dev),
      reserved: rate(report.tiers[tier]?.holdout),
      all: rate(report.tiers[tier]),
    }));
    const reliability = report.routing.calibration_bins.filter((bin) => bin.count > 0).map((bin) => ({
      threshold: `${bin.bin_start.toFixed(1)}–${bin.bin_end.toFixed(1)}`,
      confidence: percentOrNull(bin.avg_confidence),
      accuracy: percentOrNull(bin.accuracy),
    }));
    const risk = report.routing.risk_coverage_curve.map((point) => ({
      threshold: point.threshold.toFixed(2),
      coverage: point.total > 0 ? percentOrNull(point.coverage) : null,
      risk: point.accepted > 0 ? percentOrNull(point.risk) : null,
    }));
    const historySeries = [
      ["tier1", "Basic checks", "", "var(--rr-type-azure-ink)"],
      ["tier2", "Difficult or ambiguous", "6 3", "var(--rr-type-violet-ink)"],
      ["tier3", "Challenging inputs", "2 3", "var(--rr-type-plum-ink)"],
      ["routingTop1", "First role suggestion", "9 3 2 3", "var(--rr-type-indigo-ink)"],
      ["injMicroF1", "Instruction micro F1", "4 4", "var(--rr-type-graphite-ink)"],
    ];
    const matrixMapped = roles.some((expected) => roles.some((actual) => hasMatrixCell(expected, actual)));
    return (
      <section className="space-y-4" aria-labelledby="advanced-heading">
        <div>
          <RecordType kind="evidence" compact />
          <h2 id="advanced-heading" className="mt-2 font-semibold">Advanced benchmark diagnostics</h2>
          <p className="text-sm text-secondary">Benchmark run time {timeLabel(report.generated_at)}</p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[
            { title: "Instruction scores", data: [
              ["Micro F1", metricPercent(report.injection.micro_f1)], ["Macro F1", metricPercent(report.injection.macro_f1)],
              ["Exact matches", metricPercent(report.injection.exact_match_rate)], ["Budget misses", metricPercent(report.injection.budget_eviction_miss_rate)],
            ]},
            { title: "Role suggestions", data: [
              ["First choice", metricPercent(report.routing.top1_accuracy)], ["Top two", metricPercent(report.routing.top2_accuracy)],
              ["Calibration error", metricNumber(report.routing.ece)], ["Brier score", metricNumber(report.routing.brier)],
            ]},
            { title: "Role limits and handoffs", data: [
              ["Violations detected", metricPercent(report.boundary.violation_catch_rate)],
              ["Permitted work flagged", metricPercent(report.boundary.benign_false_block_rate)],
              ["Handoff comparisons passed", metricPercent(report.boundary.handoff_sanitization_rate)],
            ]},
            { title: "Wording comparisons", data: [
              ["Preserved suggestion", metricPercent(report.metamorphic.inv_pass_rate)],
              ["Target suggestion", metricPercent(report.metamorphic.dir_pass_rate)], ["Overall", metricPercent(report.metamorphic.overall_pass_rate)],
            ]},
          ].map(({ title, data }) => (
            <div key={title} className={panelStyle}>
              <h3 className="font-medium">{title}</h3>
              <dl className="mt-2 space-y-1 text-sm">{data.map(([label, value]) =>
                <div key={label} className="flex flex-wrap justify-between gap-x-2"><dt>{label}</dt><dd className="num">{value}</dd></div>)}</dl>
            </div>
          ))}
        </div>
        <div className="grid gap-4 xl:grid-cols-2">
          <div className={panelStyle}>
            <h3 className="font-medium">Pass rate by difficulty and split</h3>
            <div className="mt-3 h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={tierData}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="tier" tick={false} />
                  <YAxis domain={[0, 100]} unit="%" /><Tooltip contentStyle={tooltipStyle} /><Legend />
                  <Bar dataKey="development" name="Development" fill="var(--rr-type-azure-ink)" />
                  <Bar dataKey="reserved" name="Reserved" fill="var(--rr-type-violet-ink)" />
                  <Bar dataKey="all" name="All" fill="var(--rr-type-graphite-ink)" />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <ul className="space-y-1 text-sm text-secondary">
              {summary.tiers.map((tier) => <li key={tier.tier}>
                {benchmarkTiers[tier.tier]} · {countLabel(tier)} · Development {countLabel(tier.development)} · Reserved {countLabel(tier.reserved)}
              </li>)}
            </ul>
          </div>
          <div className={panelStyle}>
            <h3 className="font-medium">Benchmark history</h3>
            <ErrorBanner title="History could not be loaded" message={historyError} />
            {!historyError && !history.length && <p className="mt-2 text-sm text-muted">No benchmark history recorded.</p>}
            {history.length > 0 && <>
              <div className="mt-3 h-56 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={history}>
                    <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                    <XAxis dataKey="run" tick={false} /><YAxis domain={[0, 100]} unit="%" />
                    <Tooltip contentStyle={tooltipStyle} /><Legend />
                    {historySeries.map(([key, name, dash, stroke]) =>
                      <Line key={key} dataKey={key} name={name} stroke={stroke} strokeDasharray={dash} strokeWidth={2} dot={{ r: 2 }} />)}
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <ChartValues columns={["Run", ...historySeries.map(([, name]) => name)]} rows={history.map((row) => [
                row.run, row.tier1, row.tier2, row.tier3, row.routingTop1, row.injMicroF1,
              ])} />
            </>}
          </div>
          <Curve title="Role suggestion reliability" description="Compare observed accuracy with the average score in each score band."
            data={reliability} series={[["accuracy", "Observed accuracy"], ["confidence", "Average score"]]} />
          <Curve title="Role suggestion risk and coverage" description="See the share of suggestions accepted and the error rate at different cutoffs."
            data={risk} series={[["coverage", "Accepted suggestions"], ["risk", "Error rate"]]} />
        </div>
        <section className={panelStyle} aria-labelledby="routing-matrix">
          <h3 id="routing-matrix" className="font-medium">Role routing matrix</h3>
          <p className="mt-1 text-sm text-secondary">Compare expected roles with roles counted by the benchmark. Available links open the cases counted in that cell.</p>
          {!matrixMapped && <p className="mt-2 text-sm text-secondary">This report has no cells with a recoverable case list.</p>}
          <div className="rr-focus mt-3 overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable role routing matrix">
            <table className="w-full border-collapse text-sm">
              <thead><tr className="border-b border-border">
                <th scope="col" className="p-2 text-left">Expected / Counted</th>
                {roles.map((role) => <th scope="col" key={role} className="p-2">{matrixLabel(role)}</th>)}
              </tr></thead>
              <tbody>
                {roles.map((expected) => <tr key={expected} className="border-b border-border">
                  <th scope="row" className="p-2 text-left">{matrixLabel(expected)}</th>
                  {roles.map((actual) => {
                    const count = matrixCount(expected, actual);
                    return <td key={actual} className="p-1 text-center">
                      {hasMatrixCell(expected, actual) ? <button type="button" className={`${buttonStyle} num`}
                        aria-label={`${count} cases, expected ${matrixLabel(expected)}, counted ${matrixLabel(actual)}`}
                        onClick={() => onSelectMatrixCell(expected, actual)}>{count}</button>
                        : <span className="text-secondary">{count ?? "Unavailable"}{typeof count === "number" && count > 0 ? " · Details unavailable" : ""}</span>}
                    </td>;
                  })}
                </tr>)}
              </tbody>
            </table>
          </div>
        </section>
      </section>
    );
  }

  const matrixMatches = matrixFilter ? matrixCases(report.cases, matrixFilter.expected, matrixFilter.actual) : null;
  const caseList = matrixMatches ?? report.cases;
  const caseViews = new Map(caseList.map((row) => [toCheckView(row, "benchmark"), row]));
  const query = params.get("q") ?? "";
  const filters = [
    ["tier", "difficulty", "All levels", [["1", benchmarkTiers[1]], ["2", benchmarkTiers[2]], ["3", benchmarkTiers[3]]]],
    ["split", "split", "All splits", [["dev", "Development cases"], ["holdout", "Reserved cases"]]],
    ["kind", "behavior", "All behaviors", Object.entries(benchmarkGroups)],
    ["status", "result", "All results", [["pass", "Passed only"], ["fail", "Failed only"]]],
  ] as const;
  const filtered = searchChecks([...caseViews.keys()], query).filter((view) => {
    const row = caseViews.get(view)!;
    const values = { tier: String(row.tier), split: row.split, kind: row.kind, status: row.passed ? "pass" : "fail" };
    return filters.every(([key, , , options]) => {
      const filter = params.get(key);
      return !options.some(([value]) => value === filter) || values[key] === filter;
    });
  });
  const requestedSize = Number(params.get("size"));
  const pageSize = [25, 50, 100].includes(requestedSize) ? requestedSize : 25;
  const page = Math.min(Math.max(1, Math.floor(Number(params.get("page"))) || 1), Math.max(1, Math.ceil(filtered.length / pageSize)));
  const paged = filtered.slice((page - 1) * pageSize, page * pageSize);

  return (
    <section className={panelStyle} aria-labelledby="scenario-results">
      <h2 id="scenario-results" className="font-semibold">Scenario results</h2>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {filters.map(([key, label, allLabel, options]) => (
          <select key={key} aria-label={`Filter by ${label}`} className={controlStyle}
            value={options.some(([value]) => value === params.get(key)) ? params.get(key)! : ""}
            onChange={(event) => change({ [key]: event.target.value || null, page: null, case: null })}>
            <option value="">{allLabel}</option>
            {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        ))}
      </div>
      {matrixFilter && <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        <span>Expected {matrixLabel(matrixFilter.expected)}, counted {matrixLabel(matrixFilter.actual)}</span>
        <button type="button" onClick={onClearMatrixFilter} className={buttonStyle}>Clear matrix filter</button>
      </div>}
      {matrixFilter && !hasMatrixCell(matrixFilter.expected, matrixFilter.actual)
        ? <p className="mt-4 text-sm text-secondary">The case list for this matrix cell is unavailable in this report.</p>
        : filtered.length === 0 ? <p className="mt-4 text-sm text-secondary">No scenarios match these filters.</p>
        : <>
          <ul className="mt-3 divide-y divide-border">
            {paged.map((item, index) => {
              const row = caseViews.get(item)!;
              return <li key={`${row.id}:${index}`}>
                <button type="button" className="rr-focus grid w-full min-w-0 gap-2 rounded-control px-2 py-3 text-left hover:bg-page sm:grid-cols-[1fr_auto]"
                  onClick={() => onOpenCase ? onOpenCase(row.id, row) : setInlineCase(row)}>
                  <span className="min-w-0">
                    <RecordType kind="check" compact />
                    <span className="mt-1 block font-medium [overflow-wrap:anywhere]">{item.title}</span>
                    <span className="mt-0.5 block text-sm text-secondary">{benchmarkTiers[row.tier as keyof typeof benchmarkTiers] ?? "Difficulty unavailable"} · {row.split === "dev" ? "Development" : "Reserved"}</span>
                  </span>
                  <StatusBadge status={item.passed ? "passed" : "failed"} />
                </button>
              </li>;
            })}
          </ul>
          <PaginationBar total={filtered.length} page={page} pageSize={pageSize}
            onPageChange={(value) => change({ page: String(value) })}
            onPageSizeChange={(value) => change({ size: String(value), page: null })} />
        </>}
      {!onOpenCase && <ResultDetails item={inlineCase ? toCheckView(inlineCase, "benchmark") : null} onClose={() => setInlineCase(null)} />}
    </section>
  );
}

function ChartValues({ columns, rows }: { columns: string[]; rows: (string | number | null)[][] }) {
  return <details className="mt-2 text-sm">
    <summary className="rr-focus cursor-pointer font-medium">Chart values</summary>
    <div className="rr-focus mt-2 overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable chart values">
      <table className="w-full text-left">
        <thead><tr>{columns.map((column) => <th scope="col" key={column} className="px-2 py-1">{column}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => <tr key={index} className="border-t border-border">
          {row.map((value, cell) => <td key={cell} className="px-2 py-1">{typeof value === "number" ? `${value.toFixed(1)}%` : value ?? "Unavailable"}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </details>;
}
function Curve({ title, description, data, series }: {
  title: string;
  description: string;
  data: ({ threshold: string } & Record<string, string | number | null>)[];
  series: [string, string][];
}) {
  return <section className={panelStyle}>
    <h3 className="font-medium">{title}</h3>
    <p className="mt-1 text-sm text-secondary">{description}</p>
    {data.length === 0 ? <p className="mt-3 text-sm text-muted">No observations available.</p> : <>
      <div className="mt-3 h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data}>
            <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
            <XAxis dataKey="threshold" /><YAxis domain={[0, 100]} unit="%" />
            <Tooltip contentStyle={tooltipStyle} /><Legend />
            {series.map(([key, name], index) => <Line key={key} name={name} dataKey={key} strokeWidth={2}
              stroke={index ? "var(--rr-type-graphite-ink)" : "var(--rr-type-azure-ink)"}
              strokeDasharray={index ? "5 4" : undefined} dot={index ? false : { r: 2 }} />)}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <ChartValues columns={["Score or cutoff", ...series.map(([, name]) => name)]}
        rows={data.map((point) => [point.threshold, ...series.map(([key]) => point[key])])} />
    </>}
  </section>;
}
