import {useEffect, useState} from "react";
import {Link} from "react-router-dom";
import {Page} from "@/components/shell";
import {RecordType, typeClass} from "@/components/RecordType";
import {JobSummary} from "@/components/JobSummary";
import {ReviewSummary} from "@/components/ReviewSummary";
import {ReviewedEfficiency} from "@/components/EfficiencySummary";
import {ErrorBoundary} from "@/components/ErrorBoundary";
import {ResultDetails} from "@/components/ResultDetails";
import {timeLabel} from "@/lib/displayNames";
import {type ReviewedRun} from "@/lib/efficiency";
import {checkSources, groupSources, latestFailures} from "@/lib/checkLists";
import {toCheckView} from "@/lib/checkView";
import {
  isInjectionBenchmarkError, loadInjectionBenchmarkResult, loadMetricsResult, loadHistoryResult,
  loadEvalsResult, loadProposalsResult, orgDataUrl, pct, type CheckView, type MetricValue,
} from "@/lib/api";

async function snapshot() {
  const [metrics, evals, suite, history, proposals, runs] = await Promise.all([
    loadMetricsResult(), loadEvalsResult(), loadInjectionBenchmarkResult(), loadHistoryResult(), loadProposalsResult(),
    fetch(orgDataUrl("/data/economics.json"), {cache:"no-store"}).then(async r=>{
      const data = r.ok ? await r.json() : null;
      return Array.isArray(data) ? data as ReviewedRun[] : null;
    }).catch(()=>null),
  ]);
  const benchmark = suite.error || !suite.data || isInjectionBenchmarkError(suite.data) ? null : suite.data;
  return {metrics:metrics.data, rows:evals.error ? null : evals.data, benchmark, runs,
    history:history.error ? null : history.data, proposals:proposals.error ? null : proposals.data.filter(p=>p.id && p.body)};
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
  type Snapshot = Awaited<ReturnType<typeof snapshot>>;
  const [data,setData] = useState<Snapshot>();
  const [loading,setLoading] = useState(true);
  const [issues,setIssues] = useState<string[]>([]);
  const [revision,refresh] = useState(0);
  const [selected,select] = useState<CheckView|null>(null);
  useEffect(()=>{
    let active = true;
    snapshot().then(next=>{
      if (!active) return;
      const labels = {metrics:"Metrics", rows:"Recorded results", benchmark:"Scenarios", runs:"Costs", history:"History", proposals:"Proposals"};
      const missing = (Object.keys(labels) as (keyof Snapshot)[]).filter(key=>next[key] == null);
      setIssues(missing.map(key=>labels[key]));
      setData(old=>old ? {
        metrics:next.metrics ?? old.metrics, rows:next.rows ?? old.rows,
        benchmark:next.benchmark ?? old.benchmark, runs:next.runs ?? old.runs,
        history:next.history ?? old.history, proposals:next.proposals ?? old.proposals,
      } : next);
      setLoading(false);
    });
    return ()=>{active=false;};
  },[revision]);
  if(!data) return <Page title="Overview"><p role="status">Loading the organization’s records…</p></Page>;
  const {metrics:m,rows,benchmark,runs,proposals} = data;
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
  const needsRefresh = !issues.length && ( (!!live?.n && !current) || (!!practice?.n && !roleCurrent));
  return <Page title="Overview" lede="What worked, where help is needed and what the work cost.">
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-sm text-secondary">
      <span>All available records · {m?.generated_at ? "Metrics updated "+timeLabel(m.generated_at) : "Metrics update time unavailable"}</span>
      <button type="button" className={link} disabled={loading} onClick={()=>{setLoading(true);select(null);refresh(r=>r+1);}}>{loading?"Refreshing…":"Refresh overview"}</button>
    </div>
    {issues.length>0 && <p className="mb-4 rounded-lg bg-warn-tint p-3 text-sm text-warn" role="status">
      Could not refresh {issues.join(", ")}. Any figures still shown for these sources are from the last successful load and may be out of date.
    </p>}
    {needsRefresh && <p className="mb-4 rounded-lg bg-warn-tint p-3 text-sm text-warn" role="status">Some records are missing or differ from the totals. Refresh before comparing results.</p>}
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <ErrorBoundary variant="panel" name="Job results" resetKey={data}><JobSummary outcomes={m?.job_outcomes}/></ErrorBoundary>
        <section className={card+" rr-overview-run border-l-4 border-l-[var(--rr-edge)] "+typeClass("run")}>
          <RecordType kind="run" compact />
          <h2 className="mt-3 text-lg font-semibold">Did runs pass their recorded checks?</h2>
          <p className="my-2 text-2xl font-semibold tabular-nums">{m ? count(live) : "Metrics unavailable"}</p>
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
            {!current ? <p className="mt-2 text-sm text-secondary">{live?.n===0 ? "No recorded runs yet." : "Matching run details unavailable."}</p>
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
            {!benchmark ? <p>Scenario results unavailable.</p> : !benchmark.cases.length ? <p>No scenarios yet.</p> : <>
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
            {roleCurrent ? <Link className={link} to="/evals?tab=matrix&source=role_check">{count(practice)} passed</Link> : <p>{practice ? count(practice) : "Results unavailable"}</p>}
            {failedControls.filter(([source])=>source!=="role_check" || roleCurrent).map(([source, failed])=><p key={source}>
              <Link className={link} to={"/evals?tab=matrix&status=fail&source="+source}>{checkSources[source]} · {failed.length} failed</Link>
            </p>)}
          </div>
        </div>
      </section>
      {runs ? <ErrorBoundary variant="panel" name="Cost and retries" resetKey={data}><ReviewedEfficiency runs={runs} compact/></ErrorBoundary>
        : <p className={card}>Cost and retry data unavailable. <Link className={link} to="/economics">Check usage records</Link></p>}
      <ErrorBoundary variant="panel" name="Review returns" resetKey={data}><ReviewSummary reviews={m?.reviews}/></ErrorBoundary>
      {m?.review_case_coverage && m.review_case_coverage.high_findings > 0 &&
        <section className={card}>
          <h2 className="font-semibold">Regression coverage for high-severity findings</h2>
          <p className="mt-2 text-sm text-secondary">{m.review_case_coverage.high_findings} findings · {m.review_case_coverage.runnable} runnable · {m.review_case_coverage.reduced} reduced examples · {m.review_case_coverage.neither} without a scored case</p>
          <p className="text-sm">Across all severities, {m.review_case_coverage.unscored} examples await human evaluation.</p>
        </section>}
      <ErrorBoundary variant="panel" name="Check history" resetKey={data}><History raw={data.history}/></ErrorBoundary>
      <div className="grid gap-4 md:grid-cols-2">
        <section className={card}><h2 className="font-semibold">Instructions and policies</h2>
          <p className="my-2 text-sm text-secondary">{notes?.n && notes.consulted!=null ? notes.consulted+" of "+notes.n+" documents were supplied at least once during checks or live work." : "Document coverage unavailable."} Inclusion alone cannot show whether instructions were followed.</p>
          <Link to="/knowledge" className={link+" text-sm"}>Browse documents</Link>
        </section>
        <section className={card}><RecordType kind="proposal" compact/><h2 className="mt-2 font-semibold">Proposed changes</h2>
          <p className="my-2 text-sm text-secondary">{proposals ? proposals.length+" proposals in this snapshot" : "Proposals unavailable"}</p>
          <Link to="/knowledge?tab=proposals" className={link+" text-sm"}>Review proposals</Link>
        </section>
      </div>
      <details className={card}><summary className="cursor-pointer font-semibold">How reliable are these checks?</summary>
        <p className="mt-3 text-sm">Reported success despite an independently observed failure · {m?.silent_failure_rate?.n ? pct(m.silent_failure_rate.value)+" of "+m.silent_failure_rate.n+" jobs with an observation and definite report" : "No eligible job reports"}</p>
        <p className="mt-2 text-sm">Automated ratings compared with human reviews · {m?.judge_calibration?.n ? pct(m.judge_calibration.accuracy)+" agreement across "+m.judge_calibration.n+" reviews" : "No paired human reviews"}</p>
        <Link className={link+" mt-3 inline-block text-sm"} to="/correlation">Explore score analysis</Link>
      </details>
    </div>
    <ResultDetails item={selected} onClose={()=>select(null)}/>
  </Page>;
}
