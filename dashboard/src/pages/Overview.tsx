import {useEffect, useState} from "react";
import {Link} from "react-router-dom";
import {Page} from "@/components/shell";
import {RecordType, typeClass} from "@/components/RecordType";
import {JobSummary} from "@/components/JobSummary";
import {ReviewSummary} from "@/components/ReviewSummary";
import {ReviewedEfficiency} from "@/components/EfficiencySummary";
import {ErrorBoundary} from "@/components/ErrorBoundary";
import {ResultDetails} from "@/components/ResultDetails";
import {Placeholder} from "@/components/Placeholder";
import {timeLabel} from "@/lib/displayNames";
import {type ReviewedRun} from "@/lib/efficiency";
import {checkSources, groupSources, latestFailures} from "@/lib/checkLists";
import {toCheckView} from "@/lib/checkView";
import {queueReport} from "@/lib/reportQueue";
import {useTeamScope} from "@/lib/teamScope";
import {
  isInjectionBenchmarkError, loadInjectionBenchmarkResult, loadMetricsResult, loadHistoryResult,
  loadEvalsResult, loadProposalsResult, orgDataUrl, pct, type CheckView, type InjectionBenchmarkReport,
  type EvalRow, type LoadResult, type MetricsFile, type MetricValue, type ProposalRow,
} from "@/lib/api";

// A report is missing while it is being read, and null when it could not be read.
type Reports = {
  metrics?: MetricsFile | null; runs?: ReviewedRun[] | null; rows?: EvalRow[] | null;
  benchmark?: InjectionBenchmarkReport | null; history?: string | null; proposals?: ProposalRow[] | null;
};
const labels: Record<keyof Reports, string> = {
  metrics:"Metrics", rows:"Recorded results", benchmark:"Scenarios", runs:"Costs", history:"History", proposals:"Proposals",
};
const names = Object.keys(labels) as (keyof Reports)[];
const QUICK_DATA_WAIT_MS = 1500;

// Hands over each report as it arrives. The queue sends the first three at once. Metrics and results
// are compared, so they are asked for together to come from the same export. Costs have an export of
// their own. The others are ready as soon as the metrics are.
function readReports(signal: AbortSignal, onReport: (report: Reports) => void) {
  const usable = <T,>(result: LoadResult<T>) => result.error ? null : result.data;
  return Promise.all([
    loadMetricsResult(signal).then(r=>onReport({metrics:usable(r)})),
    loadEvalsResult(signal).then(r=>onReport({rows:usable(r)})),
    queueReport(async ()=>{
      const r = await fetch(orgDataUrl("/data/economics.json"), {cache:"no-store", signal});
      const data = r.ok ? await r.json() : null;
      return Array.isArray(data) ? data as ReviewedRun[] : null;
    }, signal).catch(()=>null).then(runs=>onReport({runs})),
    loadInjectionBenchmarkResult(signal).then(r=>{
      const suite = usable(r);
      onReport({benchmark:!suite || isInjectionBenchmarkError(suite) ? null : suite});
    }),
    loadHistoryResult(signal).then(r=>onReport({history:usable(r)})),
    loadProposalsResult(undefined, signal).then(r=>onReport({proposals:usable(r)?.filter(p=>p.id && p.body) ?? null})),
  ]);
}

const card = "rounded-xl border border-border bg-surface p-5";
const link = "font-medium text-accent-mid underline underline-offset-4";
const count = (v?: MetricValue) => v?.n && v.passed != null ? v.passed.toLocaleString()+" of "+v.n.toLocaleString()
  : v?.n && Number.isFinite(v.value) ? pct(v.value) + " of " + v.n + " records" : "No measured results";

function History({raw}: {raw:string|null}) {
  const points = raw?.trim().split("\n").filter(Boolean).map(line=>{
    try {
      const data = JSON.parse(line);
      const metric = data.recorded_pass_rate ?? data.verified_task_success_rate;
      return {time:timeLabel(data.generated_at), value:metric?.n > 0 && Number.isFinite(metric.value) ? metric.value as number : null};
    } catch {return {time:"Unreadable snapshot",value:null};}
  }) ?? [];
  return <details className={card}>
    <summary className="cursor-pointer font-semibold">Recorded checks over time</summary>
    <p className="my-3 text-sm text-secondary">Each snapshot covers all eligible runs available at that time. The counts can overlap.</p>
    {!points.length && <p>{raw === null ? "History unavailable." : "No snapshots yet."}</p>}
    <ol className="max-h-64 overflow-auto">{points.reverse().map((point,i)=><li key={i} className="flex flex-wrap items-center gap-3 py-1 text-sm">
      <span className="w-44">{point.time}</span>
      {point.value === null ? "Unavailable" : <><meter className="min-w-16 flex-1" aria-label="Recorded pass rate" value={point.value} min={0} max={1}/><span className="tabular-nums">{pct(point.value)}</span></>}
    </li>)}</ol>
  </details>;
}

export function OverviewPage() {
  const {snapshot:{teamsLoaded}} = useTeamScope();
  const [waited,setWaited] = useState(false);
  const [data,setData] = useState<Reports>({});
  const [loading,setLoading] = useState(true);
  const [issues,setIssues] = useState<string[]>([]);
  const [revision,refresh] = useState(0);
  const [selected,select] = useState<CheckView|null>(null);
  // Organizations and teams come first. The reports start after them, or after a short wait.
  useEffect(()=>{
    const timer = setTimeout(()=>setWaited(true), QUICK_DATA_WAIT_MS);
    return ()=>clearTimeout(timer);
  },[]);
  // The team list can go back to loading for a retry. That must not cancel reports already on their way.
  useEffect(()=>{ if (teamsLoaded) setWaited(true); },[teamsLoaded]);
  const ready = teamsLoaded || waited;
  useEffect(()=>{
    if (!ready) return;
    const controller = new AbortController();
    const {signal} = controller;
    const next: Reports = {};
    void readReports(signal, report=>{
      if (signal.aborted) return;
      Object.assign(next, report);
      // The first load fills in as reports arrive. A refresh keeps the old figures until all are in.
      if (!revision) setData(old=>({...old, ...report}));
    }).then(()=>{
      if (signal.aborted) return;
      setIssues(names.filter(key=>next[key] == null).map(key=>labels[key]));
      setData(old=>Object.fromEntries(names.map(key=>[key, next[key] ?? old[key] ?? null])) as Reports);
      setLoading(false);
    });
    return ()=>controller.abort();
  },[ready, revision]);
  const {metrics:m,rows,benchmark,runs,history,proposals} = data;
  const firstLoad = loading && !revision;
  const pending = (...reports: unknown[]) => firstLoad && reports.includes(undefined);
  const live = m?.recorded_pass_rate ?? m?.verified_task_success_rate;
  const practice = m?.role_eval_pass_rate;
  const notes = m?.knowledge_consultation_rate;
  const matches = (source:string, metric?:MetricValue) => {
    if (!rows || !metric?.n || issues.includes("Metrics") || issues.includes("Recorded results")) return false;
    const eligible = rows.filter(r=>r.source===source);
    return eligible.length===metric.n && (metric.passed==null || eligible.filter(r=>r.passed).length===metric.passed);
  };
  const current = matches("live_run",live);
  const roleCurrent = matches("role_check",practice);
  const failedCases = benchmark?.cases.filter(c=>!c.passed) ?? [];
  const newest = rows ? latestFailures(rows,"live_run") : [];
  const failedControls = [...groupSources((rows ?? []).filter(r=>r.passed===false))]
    .filter(([source])=>!["live_run","completion","unknown"].includes(source));
  const needsRefresh = !loading && !issues.length && ( (!!live?.n && !current) || (!!practice?.n && !roleCurrent));
  return <Page title="Overview" lede="What worked, where help is needed and what the work cost.">
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-sm text-secondary">
      <span>All available records · {m?.generated_at ? "Metrics updated "+timeLabel(m.generated_at) : m === undefined ? "Reading metrics" : "Metrics update time unavailable"}</span>
      <button type="button" className={link} disabled={loading} onClick={()=>{setLoading(true);select(null);refresh(r=>r+1);}}>{firstLoad?"Loading…":loading?"Refreshing…":"Refresh overview"}</button>
    </div>
    <p role="status" className={firstLoad ? "mb-4 text-sm text-secondary" : "sr-only"}>{firstLoad && "Reading this organization’s reports. The first time can take a while. You can open any other page meanwhile."}</p>
    {issues.length>0 && <p className="mb-4 rounded-lg bg-warn-tint p-3 text-sm text-warn" role="status">
      Could not refresh {issues.join(", ")}. Any figures still shown for these sources are from the last successful load and may be out of date.
    </p>}
    {needsRefresh && <p className="mb-4 rounded-lg bg-warn-tint p-3 text-sm text-warn" role="status">Some records are missing or differ from the totals. Refresh before comparing results.</p>}
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <ErrorBoundary variant="panel" name="Job results" resetKey={data}>{pending(m)
          ? <section className={card+" rr-overview-job border-l-4 border-l-[var(--rr-edge)] "+typeClass("job")}>
            <RecordType kind="job" compact />
            <h2 className="mt-3 text-lg font-semibold">Did the work achieve its goal?</h2>
            <Placeholder/>
          </section>
          : <JobSummary outcomes={m?.job_outcomes}/>}</ErrorBoundary>
        <section className={card+" rr-overview-run border-l-4 border-l-[var(--rr-edge)] "+typeClass("run")}>
          <RecordType kind="run" compact />
          <h2 className="mt-3 text-lg font-semibold">Did runs pass their recorded checks?</h2>
          {pending(m) ? <Placeholder lines={2}/> : <p className="my-2 text-2xl font-semibold tabular-nums">{m ? count(live) : "Metrics unavailable"}</p>}
          {live && live.n>0 && Number.isFinite(live.value) && <div className="mb-2 flex items-center gap-3">
            <div className="rr-progress-track h-2 flex-1 overflow-hidden rounded-full bg-page"><div className="h-full bg-pass" style={{width:pct(live.value)}}/></div>
            <span className="rr-progress-passed text-sm tabular-nums">{pct(live.value)} passed</span>
          </div>}
          <p className="text-sm text-secondary">A pass means the run followed its rules and no failure was reported. The outcome may still be unknown. One job can involve several runs.</p>
          {current && <Link className={link+" mt-4 inline-block text-sm"} to="/evals?tab=matrix&source=live_run">Inspect recorded runs</Link>}
        </section>
      </div>
      <section className={card}>
        <h2 className="text-lg font-semibold">What needs attention?</h2>
        <div className="mt-4 grid gap-6 lg:grid-cols-2">
          <div><h3 className="font-medium">Recent run failures</h3>
            {pending(m,rows) ? <Placeholder lines={5}/> : !current ? <p className="mt-2 text-sm text-secondary">{live?.n===0 ? "No recorded runs yet." : "Matching run details unavailable."}</p>
              : !newest.length ? <p className="mt-2 text-sm text-secondary">No failures in these runs.</p>
              : <><ul className="my-2 divide-y divide-border">{newest.map((row,i)=>{
                const item = toCheckView(row,"eval");
                const url = "/evals?tab=matrix&source=live_run&result="+encodeURIComponent(row.record_ref ?? "");
                return <li className="py-2 text-sm" key={i}>
                  {row.record_ref ? <Link className={link} to={url}>{item.title}</Link> : <button className={link+" text-left"} onClick={()=>select(item)}>{item.title}</button>}
                  <p className="mt-1 text-secondary">{timeLabel(row.occurred_at ?? row.timestamp)} · {item.reason}</p>
                </li>;
              })}</ul><Link className={link+" text-sm"} to="/evals?tab=matrix&source=live_run&status=fail">See all failed runs</Link></>}
          </div>
          <div className="space-y-3 text-sm">
            <h3 className="text-base font-medium">Practice scenarios</h3>
            {pending(benchmark) ? <Placeholder/> : !benchmark ? <p>Scenario results unavailable.</p> : !benchmark.cases.length ? <p>No scenarios yet.</p> : <>
              <p>{benchmark.cases.length-failedCases.length} of {benchmark.cases.length} passed · Required checks {benchmark.cases.some(c=>c.tier===1 && c.split==="dev") ? benchmark.gate.passed ? "passed" : "failed" : "unavailable"}</p>
              {failedCases.slice(0,3).map((c,i)=>{
                const item = toCheckView(c,"benchmark");
                return <div key={i}>
                  {item.ref ? <Link className={link} to={"/evals?tab=cases&case="+encodeURIComponent(item.ref)}>{item.title}</Link>
                    : <button type="button" className={link+" text-left"} onClick={()=>select(item)}>{item.title}</button>}
                  <p className="mt-1 text-secondary">{item.reason}</p>
                </div>;
              })}
              <Link className={link+" inline-block"} to={failedCases.length?"/evals?tab=cases&status=fail":"/evals?tab=cases"}>{failedCases.length ? "See failed scenarios" : "See all scenarios"}</Link>
            </>}
            <h3 className="border-t border-border pt-3 text-base font-medium">Role and rule checks</h3>
            {pending(m,rows) ? <Placeholder lines={2}/> : roleCurrent ? <Link className={link} to="/evals?tab=matrix&source=role_check">{count(practice)} passed</Link> : <p>{practice ? count(practice) : "Results unavailable"}</p>}
            {failedControls.filter(([source])=>source!=="role_check" || roleCurrent).map(([source, failed])=><p key={source}>
              <Link className={link} to={"/evals?tab=matrix&status=fail&source="+source}>{checkSources[source]} · {failed.length} failed</Link>
            </p>)}
          </div>
        </div>
      </section>
      {pending(runs) ? <section className={card}><h2 className="text-lg font-semibold">How efficient was reviewed work?</h2><Placeholder/></section>
        : runs ? <ErrorBoundary variant="panel" name="Cost and retries" resetKey={data}><ReviewedEfficiency runs={runs} compact/></ErrorBoundary>
        : <p className={card}>Cost and retry data unavailable. <Link className={link} to="/economics">Check usage records</Link></p>}
      <ErrorBoundary variant="panel" name="Review returns" resetKey={data}>{pending(m)
        ? <section className={card}><h2 className="text-lg font-semibold">How often does work come back?</h2><Placeholder/></section>
        : <ReviewSummary reviews={m?.reviews}/>}</ErrorBoundary>
      {m?.review_case_coverage && m.review_case_coverage.high_findings > 0 &&
        <section className={card}>
          <h2 className="font-semibold">Regression coverage for high-severity findings</h2>
          <p className="mt-2 text-sm text-secondary">{m.review_case_coverage.high_findings} findings · {m.review_case_coverage.runnable} runnable · {m.review_case_coverage.reduced} reduced examples · {m.review_case_coverage.neither} without a scored case</p>
          <p className="text-sm">Across all severities, {m.review_case_coverage.unscored} examples await human evaluation.</p>
        </section>}
      <ErrorBoundary variant="panel" name="Check history" resetKey={data}>{pending(history)
        ? <section className={card}><h2 className="font-semibold">Recorded checks over time</h2><Placeholder lines={1}/></section>
        : <History raw={history ?? null}/>}</ErrorBoundary>
      <div className="grid gap-4 md:grid-cols-2">
        <section className={card}><h2 className="font-semibold">Instructions and policies</h2>
          {pending(m) ? <Placeholder lines={2}/> : <p className="my-2 text-sm text-secondary">{notes?.n && notes.consulted!=null ? notes.consulted+" of "+notes.n+" documents were supplied at least once during checks or live work." : "Document coverage unavailable."} Inclusion alone cannot show whether instructions were followed.</p>}
          <Link to="/knowledge" className={link+" text-sm"}>Browse documents</Link>
        </section>
        <section className={card}><RecordType kind="proposal" compact/><h2 className="mt-2 font-semibold">Proposed changes</h2>
          {pending(proposals) ? <Placeholder lines={1}/> : <p className="my-2 text-sm text-secondary">{proposals ? proposals.length+" proposals in this snapshot" : "Proposals unavailable"}</p>}
          <Link to="/knowledge?tab=proposals" className={link+" text-sm"}>Review proposals</Link>
        </section>
      </div>
      <details className={card}><summary className="cursor-pointer font-semibold">How reliable are these checks?</summary>
        {pending(m) ? <Placeholder lines={2}/> : <><p className="mt-3 text-sm">Reported success despite an independently observed failure · {m?.silent_failure_rate?.n ? pct(m.silent_failure_rate.value)+" of "+m.silent_failure_rate.n+" jobs with an observation and definite report" : "No eligible job reports"}</p>
        <p className="mt-2 text-sm">Automated ratings compared with human reviews · {m?.judge_calibration?.n ? pct(m.judge_calibration.accuracy)+" agreement across "+m.judge_calibration.n+" reviews" : "No paired human reviews"}</p></>}
        <Link className={link+" mt-3 inline-block text-sm"} to="/correlation">Explore score analysis</Link>
      </details>
    </div>
    <ResultDetails item={selected} onClose={()=>select(null)}/>
  </Page>;
}
