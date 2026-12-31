import { useSavedNames } from "@/lib/teamScope";
import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { formatRunLabel, InjectionBenchmark, type HistoryPoint, type MatrixFilter } from "@/components/InjectionBenchmark";
import { RecordType } from "@/components/RecordType";
import { ResultDetails } from "@/components/ResultDetails";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { PaginationBar, StatusBadge, SubTabs } from "@/components/ui";
import {
  isInjectionBenchmarkError, loadEvalsResult, loadHistoryResult, loadInjectionBenchmarkResult,
  type CheckView, type EvalRow, type InjectionBenchmarkCase, type InjectionBenchmarkReport, type LoadResult,
} from "@/lib/api";
import { benchmarkGroups, percentOrNull } from "@/lib/benchmarkSummary";
import { checkSources, groupAttempts, groupSources, searchChecks } from "@/lib/checkLists";
import { toCheckView } from "@/lib/checkView";
import { definitionName, timeLabel } from "@/lib/displayNames";

type EvalsTab = "overview" | "diagnostics" | "cases" | "matrix";
type Source = keyof typeof checkSources;
const validTabs: EvalsTab[] = ["overview", "diagnostics", "cases", "matrix"];
const sourceKeys = Object.keys(checkSources) as Source[];
const fieldStyle = "rr-focus min-h-10 max-w-full rounded-control border border-border bg-surface px-3 py-1.5 text-sm";
const panelStyle = "min-w-0 rounded-control border border-border bg-surface p-4";

function sourceFor(source?: string): Source {
  return source && Object.hasOwn(checkSources, source) ? source as Source : "unknown";
}

function historyPoints(data: string): HistoryPoint[] {
  const points: HistoryPoint[] = [];
  for (const [index, line] of data.split("\n").entries()) {
    try {
      const parsed = JSON.parse(line);
      const benchmark = parsed?.injection_benchmark;
      if (!benchmark || typeof benchmark !== "object") continue;
      points.push({
        run: formatRunLabel(parsed?.generated_at, index),
        tier1: percentOrNull(benchmark.tier1_pass_rate),
        tier2: percentOrNull(benchmark.tier2_pass_rate),
        tier3: percentOrNull(benchmark.tier3_pass_rate),
        routingTop1: percentOrNull(benchmark.routing_top1),
        injMicroF1: percentOrNull(benchmark.injection_micro_f1),
      });
    } catch {
      // History can be appended while the snapshot is fetched. Keep valid entries.
    }
  }
  return points;
}

function RecordButton({ item, onOpen, related }: { item: CheckView; onOpen: () => void; related?: { kind: "role" | "policy"; name: string } }) {
  return (
    <button type="button" onClick={onOpen}
      className="rr-focus grid w-full min-w-0 gap-2 rounded-control px-2 py-3 text-left hover:bg-page sm:grid-cols-[1fr_auto]">
      <span className="min-w-0">
        <RecordType kind={item.source === "live_run" ? "run" : item.source === "completion" ? "step" : "check"} compact />
        <span className="mt-1 block font-medium [overflow-wrap:anywhere]">{item.title}</span>
        {item.collection === "eval" && <span className="mt-1 block text-sm text-secondary">{timeLabel(item.occurredAt)}</span>}
        {related && <span className="mt-1 flex flex-wrap items-center gap-2 text-sm text-secondary">
          <RecordType kind={related.kind} compact />
          <span className="[overflow-wrap:anywhere]">{related.name}</span>
        </span>}
      </span>
      <StatusBadge status={item.passed ? "passed" : "failed"} />
    </button>
  );
}

export function EvalsPage() {
  useSavedNames();
  const [evals, setEvals] = useState<LoadResult<EvalRow[]> | null>(null);
  const [report, setReport] = useState<InjectionBenchmarkReport | null>(null);
  const [benchError, setBenchError] = useState<string | null>(null);
  const [benchLoaded, setBenchLoaded] = useState(false);
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [inline, setInline] = useState<{ key: string; view: CheckView } | null>(null);

  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const query = params.get("q") ?? "";
  const rawTab = params.get("tab") as EvalsTab | null;
  const source = params.get("source");
  const requestedSource = source ? sourceFor(source) : null;
  const caseRef = params.get("case");
  const resultRef = params.get("result");
  const activeTab: EvalsTab = rawTab && validTabs.includes(rawTab) ? rawTab
    : caseRef ? "cases" : source || resultRef ? "matrix" : "overview";
  const expected = params.get("expected");
  const actual = params.get("actual");
  const matrixFilter: MatrixFilter = expected && actual ? { expected, actual } : null;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void loadEvalsResult(signal).then((value) => { if (!signal.aborted) setEvals(value); });
    void loadInjectionBenchmarkResult(signal).then(({ data, error }) => {
      if (signal.aborted) return;
      if (error) setBenchError(error);
      else if (isInjectionBenchmarkError(data)) setBenchError(data.error);
      else setReport(data);
      setBenchLoaded(true);
    });
    void loadHistoryResult(signal).then(({ data, error }) => {
      if (signal.aborted) return;
      setHistoryError(error);
      setHistory(historyPoints(data));
    });
    return () => controller.abort();
  }, []);

  const records = useMemo(() => !evals?.error ? evals?.data ?? null : null, [evals]);
  const bySource = useMemo(() => groupSources(records ?? []), [records]);
  const recordViews = useMemo(() => new Map((records ?? []).map((row) => [row, toCheckView(row, "eval")])), [records]);
  const scenarioViews = useMemo(() => new Map((report?.cases ?? []).map((row) => [row, toCheckView(row, "benchmark")])), [report]);
  const recordByView = useMemo(() => new Map([...recordViews].map(([row, view]) => [view, row])), [recordViews]);
  const scenarioByView = useMemo(() => new Map([...scenarioViews].map(([row, view]) => [view, row])), [scenarioViews]);

  function patch(updates: Record<string, string | null>, options?: { replace?: boolean; state?: { fromQualityList: boolean } }) {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(updates)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, options);
  }

  const clearBrowse = { kind: null, tier: null, split: null, status: null, source: null, page: null, case: null, result: null, expected: null, actual: null };
  const setTab = (tab: string) => {
    setInline(null);
    patch({ tab, page: null, case: null, result: null });
  };
  const setQuery = (value: string) => {
    setInline(null);
    patch({ ...clearBrowse, q: value, tab: "overview" }, { replace: true });
  };

  const findCases = (id: string) => [...scenarioViews.keys()].filter((row) => scenarioViews.get(row)?.ref === id);
  const findRecords = (ref: string, filter: Source | null) =>
    [...recordViews.keys()].filter((row) => row.record_ref === ref && (!filter || sourceFor(row.source) === filter));
  const showCase = (id: string, row: InjectionBenchmarkCase) => {
    if (id && scenarioViews.get(row)?.ref === id && findCases(id).length === 1) {
      patch({ tab: activeTab, case: id, result: null }, { state: { fromQualityList: true } });
    } else {
      setInline({ key: location.key, view: { ...scenarioViews.get(row)!, ref: undefined } });
    }
  };
  const showRecord = (row: EvalRow) => {
    const view = recordViews.get(row)!;
    const group = sourceFor(row.source);
    if (view.ref && findRecords(view.ref, group).length === 1) {
      patch({ tab: activeTab, source: group, result: view.ref, case: null }, { state: { fromQualityList: true } });
    } else {
      setInline({ key: location.key, view: { ...view, ref: undefined } });
    }
  };
  const close = () => {
    if (inline?.key === location.key) setInline(null);
    else if (location.state?.fromQualityList) void navigate(-1);
    else patch({ tab: activeTab, case: null, result: null }, { replace: true });
  };

  const caseMatches = caseRef ? findCases(caseRef) : [];
  const recordMatches = resultRef && (!source || source === requestedSource) ? findRecords(resultRef, requestedSource) : [];
  const selected = caseRef && !resultRef && caseMatches.length === 1 ? scenarioViews.get(caseMatches[0])
    : resultRef && !caseRef && recordMatches.length === 1 ? recordViews.get(recordMatches[0]) : undefined;
  const selectedUnavailable = (caseRef && benchLoaded || resultRef && evals) && !selected;
  const selectedReason = caseRef && benchError || resultRef && evals?.error
    ? "The data source could not be loaded."
    : caseMatches.length > 1 || recordMatches.length > 1 || caseRef && resultRef
      ? "The link does not identify a single result." : "The requested result is unavailable in this organization.";

  const matchedScenarios = useMemo(() => searchChecks([...scenarioViews.values()], query), [scenarioViews, query]);
  const matchedRecords = useMemo(() => searchChecks([...recordViews.values()], query).map((view) => recordByView.get(view)!), [recordViews, recordByView, query]);
  const status = params.get("status");
  const visibleRecords = matchedRecords.filter((row) =>
    (!requestedSource || sourceFor(row.source) === requestedSource) &&
    (status === "fail" ? !row.passed : status === "pass" ? row.passed : true));
  const visibleGroups = groupAttempts(visibleRecords);
  const size = Number(params.get("size"));
  const pageSize = [25, 50, 100].includes(size) ? size : 25;
  const page = Math.min(Math.max(1, Math.floor(Number(params.get("page"))) || 1), Math.max(1, Math.ceil(visibleGroups.length / pageSize)));
  const pagedGroups = visibleGroups.slice((page - 1) * pageSize, page * pageSize);
  const searchActive = query.trim().length > 0;
  const searchOverview = activeTab === "overview" && searchActive;

  function renderRecord(row: EvalRow, index: number) {
    const role = row.agent_id?.startsWith("role-") ? "role"
      : row.agent_id?.startsWith("policy-") ? "policy" : undefined;
    return <li key={index}><RecordButton item={recordViews.get(row)!} onOpen={() => showRecord(row)}
      related={role ? { kind: role, name: definitionName(role, row.agent_id) } : undefined} /></li>;
  }

  const dataState = !evals
    ? <p role="status" className="text-sm text-muted">Loading recorded results…</p>
    : <ErrorBanner title="Recorded results could not be loaded" message={evals.error} />;

  return (
    <Page title="Quality checks" lede="Which checks passed, and what happened where results fell short?">
      <div className="mb-5 min-w-0 rounded-control border border-border bg-surface px-4 pt-3">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <label htmlFor="check-search" className="text-sm font-medium">Find a check</label>
          <input id="check-search" type="search" className={`${fieldStyle} w-full sm:max-w-sm`}
            placeholder="Search by name or reference" value={query} onChange={(event) => setQuery(event.target.value)} />
          {searchActive && <button type="button" className={fieldStyle} onClick={() => setQuery("")}>Clear search</button>}
        </div>
        <SubTabs ariaLabel="Quality check views" active={activeTab} onChange={setTab} tabs={[
          { id: "overview", label: searchActive ? "All matches" : "Summary" },
          { id: "cases", label: "Scenarios" },
          { id: "matrix", label: "Recorded results" },
          { id: "diagnostics", label: "Diagnostics" },
        ]} />
      </div>

      {selectedUnavailable && <div role="status" className={`${panelStyle} mb-4 flex flex-wrap items-center justify-between gap-2`}>
        <p className="text-sm font-medium">{selectedReason}</p>
        <button type="button" className={fieldStyle} onClick={close}>Clear selected result</button>
      </div>}

      {activeTab !== "matrix" && !searchOverview && (
        <ErrorBoundary variant="panel" name="Scenario results" resetKey={location.key}>
          <InjectionBenchmark report={report} benchError={benchError} history={history} loaded={benchLoaded}
            section={activeTab} matrixFilter={matrixFilter} caseParams={params} onCaseParamChange={patch} historyError={historyError}
            onOpenCase={showCase}
            onBrowseCases={(kind, failedOnly) => patch({ ...clearBrowse, q: null, tab: "cases", kind: kind ?? null, status: failedOnly ? "fail" : null })}
            onSelectMatrixCell={(expected, actual) => patch({ ...clearBrowse, q: null, tab: "cases", expected, actual })}
            onClearMatrixFilter={() => patch({ expected: null, actual: null, page: null, case: null })} />
        </ErrorBoundary>
      )}

      {activeTab === "overview" && !searchOverview && (
        <section className={`${panelStyle} mt-5`} aria-labelledby="recorded-groups">
          <h2 id="recorded-groups" className="font-semibold">Recorded results</h2>
          <div className="mt-2">{dataState}</div>
          {records && !records.length && <p className="mt-2 text-sm text-secondary">No records yet.</p>}
          {records && records.length > 0 && (
            <>
              <ul className="divide-y divide-border">
                {sourceKeys.filter((key) => key !== "completion").map((key) => {
                  const items = bySource.get(key);
                  if (!items?.length) return null;
                  const passed = items.filter((row) => row.passed).length;
                  return <li key={key} className="flex flex-wrap items-center justify-between gap-2 py-3">
                    <div><h3 className="text-sm font-medium">{checkSources[key]}</h3>
                      <p className="text-sm text-secondary">{passed} of {items.length} passed</p></div>
                    <button type="button" className={fieldStyle} aria-label={`See ${checkSources[key].toLowerCase()}`}
                      onClick={() => patch({ ...clearBrowse, tab: "matrix", source: key })}>See records</button>
                  </li>;
                })}
              </ul>
              {bySource.has("completion") && <details className="mt-3 text-sm">
                <summary className="rr-focus cursor-pointer font-medium">Technical history</summary>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <span>{bySource.get("completion")!.length} workflow completion markers</span>
                  <button type="button" className={fieldStyle}
                    onClick={() => patch({ ...clearBrowse, tab: "matrix", source: "completion" })}>See completion markers</button>
                </div>
              </details>}
            </>
          )}
        </section>
      )}

      {searchOverview && (
        <div className="space-y-4">
          <section className={panelStyle} aria-labelledby="scenario-matches">
            <h2 id="scenario-matches" className="font-semibold">Benchmark scenarios</h2>
            <div className="mt-2">
              <ErrorBanner title="Benchmark scenarios could not be loaded" message={benchError} />
              {!benchLoaded && <p role="status" className="text-sm text-muted">Loading benchmark scenarios…</p>}
              {benchLoaded && !benchError && !report && <p className="text-sm text-secondary">Benchmark scenarios are unavailable.</p>}
            </div>
            {report && !matchedScenarios.length && <p className="text-sm text-secondary">No matching scenarios.</p>}
            {report && Object.entries(benchmarkGroups).map(([kind, label]) => {
              const group = matchedScenarios.filter((view) => view.source === kind);
              if (!group.length) return null;
              return <section key={kind} className="mt-3">
                <h3 className="text-sm font-semibold">{label} · {group.length}</h3>
                <ul className="divide-y divide-border">{group.map((view, index) => {
                  const row = scenarioByView.get(view)!;
                  return <li key={`${row.id}:${index}`}><RecordButton item={view} onOpen={() => showCase(row.id, row)} /></li>;
                })}</ul>
              </section>;
            })}
          </section>
        </div>
      )}

      {(activeTab === "matrix" || searchOverview) && (
        <section className={`${panelStyle} ${searchOverview ? "mt-4" : ""}`} aria-labelledby="recorded-list">
          <h2 id="recorded-list" className="font-semibold">{activeTab === "matrix" && requestedSource ? checkSources[requestedSource] : "Recorded results"}</h2>
          {activeTab === "matrix" && <div className="mt-3 flex flex-wrap gap-2">
            <select aria-label="Filter by source" className={fieldStyle} value={requestedSource ?? ""}
              onChange={(event) => patch({ source: event.target.value || null, page: null, result: null })}>
              <option value="">All sources</option>
              {sourceKeys.map((item) => <option key={item} value={item}>{checkSources[item]}</option>)}
            </select>
            <select aria-label="Filter by result" className={fieldStyle} value={status === "fail" || status === "pass" ? status : ""}
              onChange={(event) => patch({ status: event.target.value || null, page: null, result: null })}>
              <option value="">All results</option>
              <option value="fail">Failed only</option><option value="pass">Passed only</option>
            </select>
          </div>}
          <div className="mt-2">{dataState}</div>
          {records && visibleGroups.length === 0 && (
            <EmptyState title={records.length ? "No matching records" : "No records yet"}
              hint={records.length ? "Try another search or filter." : "Recorded checks will appear here when they are available."} />
          )}
          {records && visibleGroups.length > 0 && <>
            {sourceKeys.map((groupSource) => {
              const groups = pagedGroups.filter((group) => sourceFor(group.rows[0]?.source) === groupSource);
              if (!groups.length) return null;
              const title = checkSources[groupSource];
              return <section key={groupSource} className="mt-3">
                {(requestedSource !== groupSource || searchOverview) && <h3 className="text-sm font-semibold">{title}</h3>}
                <ul className="mt-1 divide-y divide-border">
                  {groups.map((group) => group.rows.length === 1
                    ? <li key={group.key}><ul>{group.rows.map(renderRecord)}</ul></li>
                    : <li key={group.key} className="py-2">
                      <details className="rounded-control border border-border p-2.5">
                        <summary className="rr-focus cursor-pointer text-sm font-medium [overflow-wrap:anywhere]">
                          {recordViews.get(group.rows[0])!.title} · {group.rows.length} attempts · {group.rows.filter((row) => row.passed).length} passed
                        </summary>
                        <ul className="mt-2 divide-y divide-border">{group.rows.map(renderRecord)}</ul>
                      </details>
                    </li>)}
                </ul>
              </section>;
            })}
            <PaginationBar total={visibleGroups.length} page={page} pageSize={pageSize}
              onPageChange={(value) => patch({ page: String(value) })}
              onPageSizeChange={(value) => patch({ size: String(value), page: null })} />
          </>}
        </section>
      )}

      <ResultDetails item={inline?.key === location.key ? inline.view : selected ?? null} onClose={close} />
    </Page>
  );
}
