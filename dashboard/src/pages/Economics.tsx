import { FeatureCosts } from "@/components/FeatureCosts";
import { dollars, groupWork, hasCounts, membership, outside, useSessionBoard } from "@/lib/featureUse";
import { readingWords } from "@/lib/projectBoard";
import { useTeamScope } from "@/lib/teamScope";
import { isAuthoringAvailable, orgDataUrl } from "@/lib/api";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { definitionName, displayName, timeLabel } from "@/lib/displayNames";
import { RecordType } from "@/components/RecordType";
import { ReviewedEfficiency } from "@/components/EfficiencySummary";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { comparedCost } from "@/lib/efficiency";
import { isUsageUnavailable, TokenLedger, type TokenLedgerData, type TokenLedgerRow } from "@/components/TokenLedger";
import { Page } from "@/components/shell";
import { PaginationBar, StatusBadge } from "@/components/ui";

type Call = { tier: string; model: string; tokens: number; thread: string; cost?: number | null };
type Attempt = {
  number: number; tier: string; worker?: Call; reviewer?: Call;
  verified?: boolean; verification?: string; review?: string;
};
type Run = {
  batch_size?: number; item?: number; compact?: boolean; host?: string; pack_chars?: Record<string, number[]>;
  id: string; pair: string; task: string; created: string; tier: string; signal: string;
  status: string; baseline: boolean; role?: string; events: string[]; attempts: Attempt[];
  totals: Record<string, number>; cost: number | null; cost_saved?: number | null; saved: number | null; error?: string;
};
type Direct = TokenLedgerRow;
type HistoryItem = { key:string; date:string; title:string; searchText:string; kind:"direct"|"routed"; row?:Direct; rows?:Direct[]; workflowRunId?:string; run?:Run };
const fmt = (value: number) => value.toLocaleString("en-US");
function RunState({status}: {status:string}) {
  const label = new Map([["COMPLETED","Completed"],["BLOCKED","Blocked"],["INVALIDATED","Invalidated"],["ERROR","Error"]]).get(status);
  return <StatusBadge status={status==="INVALIDATED"?"attention":status} label={label} />;
}
const panel = "rounded-lg border border-border bg-surface p-5";

function RunCard({ run, byFeature }: { run: Run; byFeature: boolean }) {
  const t = run.totals;
  return <article className={panel}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-semibold">{run.item ? "Individual task "+run.item : run.baseline ? "Comparison run" : (run.batch_size ?? 1)>1 ? "Batch of "+run.batch_size : "Reviewed run"}</h3>
      <RunState status={run.status}/>
    </div>
    <p className="mt-1 text-sm text-secondary">{definitionName("role",run.role)} · {run.host === "native" ? "Suggested tier " : ""}{run.tier}{run.host === "native" ? " · Native sub-agents" : ""}</p>
    {run.pack_chars && <p className="mt-1 text-xs text-muted">{run.compact ? "Compact" : "Full"} context · Worker + reviewer packs {Object.values(run.pack_chars).reduce((sum,v)=>sum+v[1],0).toLocaleString()} characters</p>}
    <div className="mt-5 text-2xl font-semibold tabular-nums">{fmt(t.total)} tokens</div>
    <div className="my-2 flex h-2 overflow-hidden rounded-full bg-page">
      <div className="bg-accent" style={{ width: (100*t.worker/(t.total || 1))+"%" }} />
      <div className="bg-span-model" style={{ width: (100*t.reviewer/(t.total || 1))+"%" }} />
    </div>
    <div className="flex justify-between text-sm">
      <span className="text-accent">Worker {fmt(t.worker)}</span>
      <span className="text-span-model">Review {fmt(t.reviewer)}</span>
    </div>
    <p className="my-3 text-xs text-secondary">Includes {fmt(t.cached)} cached input · {fmt(t.reasoning)} reasoning · {fmt(t.retry)} retry tokens</p>
    <p>{run.cost != null ? "Estimated cost " + (byFeature ? dollars(run.cost) : "$"+run.cost.toFixed(4)) : "Cost unavailable · configure model rates"}</p>
    {run.attempts?.map(a => <div key={a.number} className="mt-4 border-t border-border pt-3 text-sm">
      <div className="flex items-center justify-between gap-2 font-medium">
        <span>Attempt {a.number} · {a.tier}</span>
        <span className={a.verified ? "text-pass" : "text-warn"}>{a.verified == null ? "Pending" : a.verified ? "Verified" : "Check failed"}</span>
      </div>
      <p className="mt-1 whitespace-pre-line text-secondary">{a.verification}</p>
      {a.reviewer && <p className="mt-2"><b>Review · {a.reviewer.tier}</b> {a.review}</p>}
      {a.worker && <details className="mt-2 text-xs text-muted"><summary className="cursor-pointer">Model and thread receipts</summary>
        {[a.worker,a.reviewer].map(c => c && <div className="mt-1 break-all font-mono" key={c.thread}>{c.model} · {c.tier} · {fmt(c.tokens)} tokens · {c.cost != null ? (byFeature ? dollars(c.cost) : "$"+c.cost.toFixed(4)) : "unpriced"} · {c.thread}</div>)}
      </details>}
    </div>)}
    {run.error && <p className="text-fail">{run.error}</p>}
    <details className="mt-3 text-xs"><summary className="cursor-pointer">Technical details</summary><code className="break-all">{run.id} · {run.role} · {run.signal} · {run.status}</code>
    <p className="mt-2 text-xs leading-5 text-secondary">{run.events?.join(" → ")}</p>
    <Link className="mt-2 block text-accent underline" to={"/traces?q="+encodeURIComponent(run.id)}>Search activity by run ID ↗</Link></details>
  </article>;
}

async function loadReport<T>(file: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(orgDataUrl(`/data/${file}.json`), {cache:"no-store",signal});
  if (!response.ok) throw new Error(`Failed to load ${file}`);
  return response.json();
}

export function EconomicsPage() {
  const { organizationId, scopeQuery, preview } = useTeamScope();
  const { board, reading, error } = useSessionBoard(preview || !isAuthoringAvailable() ? null : organizationId);
  const [single, setSingle] = useState(false);
  const index = board && membership(board.features);
  const grouped = index && !single;
  const [reviewed,setReviewed] = useState<Run[]>();
  const [reviewedError,setReviewedError] = useState(false);
  const [ledger,setLedger] = useState<TokenLedgerData>();
  const [ledgerError,setLedgerError] = useState(false);
  const [query,setQuery] = useState("");
  const [kind,setKind] = useState("all");
  const [page,setPage] = useState(1);
  useEffect(() => {
    const ctrl = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function refreshReviewed() {
      try {
        const data = await loadReport<Run[]>("economics", ctrl.signal);
        if (!Array.isArray(data)) throw new Error("Invalid economics report");
        if (ctrl.signal.aborted) return;
        setReviewed(data);
        setReviewedError(false);
      } catch { if (!ctrl.signal.aborted) setReviewedError(true); }
    }
    async function refreshLedger() {
      try {
        const data = await loadReport<TokenLedgerData>("usage", ctrl.signal);
        if (!Array.isArray(data?.rows) || !Array.isArray(data.missing)) throw new Error("Invalid usage report");
        if (ctrl.signal.aborted) return;
        setLedger(data);
        setLedgerError(false);
      } catch { if (!ctrl.signal.aborted) setLedgerError(true); }
    }
    async function refresh() {
      await Promise.all([refreshReviewed(), refreshLedger()]);
      if (!ctrl.signal.aborted) timer = setTimeout(refresh, 15000);
    }
    // Skip the effect setup immediately cleaned up by React Strict Mode.
    queueMicrotask(() => { if (!ctrl.signal.aborted) void refresh(); });
    return () => { clearTimeout(timer); ctrl.abort(); };
  },[]);
  const runs = reviewed ?? [];
  const routed = runs.filter(r => !r.baseline);
  const directById = new Map<string,Direct>();
  for (const row of ledger?.rows ?? []) {
    if (row.stage !== "direct") continue;
    const old = directById.get(row.id);
    directById.set(row.id,old ? {
      ...old,...row,
      sessions:[...new Set([...old.sessions,...row.sessions])],
      tasks:[...new Set([...(old.tasks ?? []),...(row.tasks ?? [])])],
      workflow_run_ids:[...new Set([...(old.workflow_run_ids ?? []),...(row.workflow_run_ids ?? [])])],
      roles:[...new Set([...(old.roles ?? []),...(row.roles ?? [])])],
    } : row);
  }
  const directGroups = new Map<string,Direct[]>();
  const standalone:Direct[] = [];
  for (const row of directById.values()) {
    const ids = board ? row.sessions : row.workflow_run_ids ?? [];
    if (ids.length !== 1) standalone.push(row);
    else {
      if (!directGroups.has(ids[0])) directGroups.set(ids[0], []);
      directGroups.get(ids[0])!.push(row);
    }
  }
  const directHistory:HistoryItem[] = [
    ...[...directGroups.entries()].map(([id,rows])=>{
      const workflowRunId = board ? undefined : id;
      const title=displayName({kind:board ? "session" : "workflow", title:rows.flatMap(r=>r.tasks ?? [])[0], id, timestamp:rows[0].created});
      const date=rows.map(row=>row.created).sort().at(-1) ?? "";
      const searchText=[id,title,...rows.flatMap(row=>[row.id,...row.sessions,...(board ? row.workflow_run_ids ?? [] : []),...(row.tasks ?? []),...(row.roles ?? [])])].join(" ");
      return {key:(board ? "session-" : "workflow-")+id,date,title,searchText,kind:"direct" as const,row:rows[0],rows,workflowRunId};
    }),
    ...standalone.map(row=>{
      const title=displayName({kind:"session",title:row.tasks?.[0],id:row.id,timestamp:row.created});
      return {key:"direct-"+row.id,date:row.created,title,searchText:[title,row.id,...(row.tasks ?? []),...row.sessions,...(row.roles ?? []),...(row.workflow_run_ids ?? [])].join(" "),kind:"direct" as const,row,rows:[row]};
    }),
  ];
  function groupId(item: HistoryItem) {
    if (!index) return outside;
    return item.run ? index.reviewed(item.run.id) : index.group(item.row?.sessions ?? []);
  }
  const history:HistoryItem[] = [
    ...directHistory,
    ...routed.map(run => ({key:"run-"+run.id,date:run.created,title:displayName({kind:"run",title:run.task,id:run.id,timestamp:run.created}),searchText:run.task+" "+run.id,kind:"routed" as const,run})),
  ].filter(item => (kind === "all" || item.kind === kind) && (item.searchText + (index ? " " + index.title(groupId(item)) + " " + (index.project(groupId(item)) ?? "") : "")).toLowerCase().includes(query.toLowerCase()))
   .sort((a,b)=>b.date.localeCompare(a.date));
  const groups = grouped ? groupWork(history, groupId) : null;
  const total = groups?.length ?? history.length;
  const safePage = Math.min(page, Math.max(1, Math.ceil(total/10)));
  const historyLoaded = (kind === "direct" || Boolean(reviewed && !reviewedError)) &&
    (kind === "routed" || Boolean(ledger && !ledgerError));
  const reviewedStatus = reviewedError
    ? reviewed ? "Reviewed work refresh failed. Showing previous results." : "Reviewed work unavailable."
    : !reviewed ? "Loading reviewed work…" : !routed.length ? "No reviewed work yet." : "";
  const renderEntry = (item: HistoryItem) => item.row ? (() => {
      const receipts=item.rows ?? [item.row!];
      const measured=receipts.filter(receipt=>board ? hasCounts(receipt) : receipt.usage && !isUsageUnavailable(receipt));
      const tokens=measured.reduce((total,receipt)=>total+(receipt.usage?.total ?? 0),0);
      const measuredLabel=measured.length ? fmt(tokens)+" measured tokens"+(measured.length<receipts.length ? " · measured only" : "") : "Usage unavailable";
      const ambiguous=!board && item.row!.workflow_run_ids && item.row!.workflow_run_ids.length>1 ? item.row!.workflow_run_ids : [];
      return <details key={item.key} className="mb-2 rounded-lg border border-border bg-surface p-4">
        <summary className="cursor-pointer"><span className="font-medium"><RecordType kind={item.workflowRunId ? "workflow" : "session"} compact /> {item.title}</span> <span className="text-sm text-secondary">· {timeLabel(item.date)} · {receipts.length} unique receipt{receipts.length===1?"":"s"} · {measuredLabel}</span></summary>
        {item.workflowRunId && <p className="mt-2 text-xs text-muted">Feature workflow run {item.workflowRunId}</p>}
        {ambiguous.length>1 && <p className="mt-2 text-sm text-warn">Ambiguous receipt link: {ambiguous.join(", ")}. Kept as a standalone entry.</p>}
        <div className="mt-3 space-y-2">{receipts.map(receipt=>{
          const unavailable = isUsageUnavailable(receipt);
          const usage = unavailable || (board && !hasCounts(receipt)) ? null : receipt.usage;
          return <div key={receipt.id} className="rounded border border-border p-3">
            <p className="font-medium">{receipt.roles?.length ? receipt.roles.map(id=>definitionName("role",id)).join(", ") : "Role unrecorded"} <span className="text-sm font-normal text-secondary">· {receipt.stage==="direct" ? "Direct receipt" : receipt.stage} · {timeLabel(receipt.created)} · {unavailable ? "Unavailable" : receipt.status}</span></p>
            {receipt.tasks?.map((task, i)=><p key={i} className="mt-1 text-sm text-secondary">{task}</p>)}
            <p className="mt-1 text-sm text-secondary">{usage ? fmt(usage.total)+" tokens" : "Token usage unavailable"} · {unavailable ? "No token receipt collected" : (receipt.provider || "Unknown provider") + " · " + (receipt.model || "Unknown model") + " · " + (receipt.tier || "Unknown effort")} · {!usage || receipt.cost == null ? "Cost unavailable" : "Estimated " + (board ? dollars(receipt.cost) : "$"+receipt.cost.toFixed(4))}</p>
            <p className="mt-1 break-all font-mono text-xs text-muted">{unavailable ? "Session" : "Turn"} {unavailable ? receipt.sessions.join(", ") || receipt.id : receipt.id}{receipt.sessions.length ? " · Sessions "+receipt.sessions.join(", ") : " · No linked harness session"}</p>
          </div>;
        })}</div>
      </details>;
    })() : item.run && <details key={item.key} className="mb-2 rounded-lg border border-border bg-surface p-4"><summary className="cursor-pointer"><span className="font-medium"><RecordType kind="run" compact /> {item.title}</span> <span className="text-sm text-secondary">· Reviewed run · {timeLabel(item.date)} · <RunState status={item.run.status}/> · {fmt(item.run.totals.total)} tokens</span></summary>{(() => { const run=item.run!; return <section className="mt-4">
      <div className="mb-1 text-xs text-muted">{timeLabel(run.created)}</div>
      <h2 className="mb-3 font-medium">{run.task}</h2>
      {run.saved != null && <div className="mb-3 rounded-control border border-border bg-surface p-4 text-sm">
        <b>{fmt(Math.abs(run.saved))} tokens {run.saved < 0 ? "extra" : "saved"} {run.totals.total+run.saved>0 ? "("+ (100*Math.abs(run.saved)/(run.totals.total+run.saved)).toFixed(2)+"%)" : ""}</b>
        <span className="ml-3 text-secondary">{fmt(run.totals.total+run.saved)} {(run.batch_size ?? 1)>1 ? "individual" : "control"} → {fmt(run.totals.total)} routed</span>
        <div>{run.cost_saved == null ? "Dollar savings unavailable · configure all model rates" : "Estimated difference · " + comparedCost(run.cost_saved)}</div>
      </div>}
      {run.saved == null && <p className="mb-2 text-sm text-warn">Excluded from savings until both runs complete.</p>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <RunCard run={run} byFeature={Boolean(board)}/>
        <div className="space-y-3">{runs.filter(r => r.baseline && r.pair===run.pair).sort((a,b)=>(a.item??0)-(b.item??0)).map(r => <RunCard key={r.id} run={r} byFeature={Boolean(board)}/>)}</div>
      </div>
    </section>; })()}</details>;
  return <Page title="Cost and efficiency" lede="Explore completed work, repeated attempts and estimated model charges.">
    {reviewedStatus && <p role="status" className="mb-3 text-sm text-secondary">{reviewedStatus}</p>}
    {reviewed && <ErrorBoundary variant="panel" name="Cost and retries"><ReviewedEfficiency runs={reviewed} /></ErrorBoundary>}
    <div className="my-5"><ErrorBoundary variant="panel" name="Token ledger"><TokenLedger byFeature={Boolean(board)} data={ledger} error={ledgerError} /></ErrorBoundary></div>
    {reading && <p role="status">{readingWords(reading)}</p>}
    {error && <p role="status">{error}</p>}
    {board && ledger && <ErrorBoundary variant="panel" name="Cost by feature">
      <FeatureCosts features={board.features} ledger={ledger} scope={scopeQuery} />
    </ErrorBoundary>}
    <div className="mb-4 flex flex-wrap items-end gap-3">
      {board && <label className="text-sm">Show <select className="rounded-control border border-border bg-surface p-2"
        value={single ? "sessions" : "features"} onChange={e => { setSingle(e.target.value === "sessions"); setPage(1); }}>
        <option value="features">Features</option><option value="sessions">Single sessions</option>
      </select></label>}
      <div className="mr-auto"><h2 className="text-lg font-semibold">Recent work</h2><p className="text-sm text-secondary">Direct sessions and reviewed runs, newest first. Expand an entry for details.</p></div>
      <label className="text-sm">Search <input className="ml-2 rounded-control border border-border p-2" value={query} onChange={e=>{setQuery(e.target.value);setPage(1);}} placeholder="Task or session ID" /></label>
      <label className="text-sm">Type <select className="ml-2 rounded-control border border-border p-2" value={kind} onChange={e=>{setKind(e.target.value);setPage(1);}}><option value="all">All work</option><option value="direct">Direct sessions</option><option value="routed">Reviewed runs</option></select></label>
    </div>
    {groups && index ? groups.slice((safePage-1)*10, safePage*10).map(([id, entries]) =>
      <details key={id} className="mb-2 rounded-control border border-border p-3 [overflow-wrap:anywhere]">
        <summary className="cursor-pointer py-2 font-semibold">{index.title(id)} ({entries.length})
          {index.project(id) && <span className="block text-xs font-normal text-secondary">{index.project(id)}</span>}
        </summary>
        {entries.map(renderEntry)}
      </details>
    ) : history.slice((safePage-1)*10, safePage*10).map(renderEntry)}
    {historyLoaded && !history.length && <p className="py-4 text-sm text-secondary">No work matches these filters.</p>}
    <PaginationBar total={total} page={safePage} pageSize={10} onPageChange={setPage} />
  </Page>;
}
