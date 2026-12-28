import { orgDataUrl } from "@/lib/api";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { TokenLedger } from "@/components/TokenLedger";
import { Page } from "@/components/shell";
import { PaginationBar } from "@/components/ui";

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
type Direct = { id:string; stage:string; created:string; status:string; model:string|null; tier:string|null; provider?:string|null; sessions:string[]; tasks?:string[]; workflow_run_ids?:string[]; roles?:string[]; usage:{total:number;cached:number;reasoning:number}|null; cost:number|null; usage_status?:string };
type HistoryItem = { key:string; date:string; title:string; searchText:string; kind:"direct"|"routed"; row?:Direct; rows?:Direct[]; workflowRunId?:string; run?:Run };
const fmt = (value: number) => value.toLocaleString("en-US");
const complete = (run: Run) => run.status === "COMPLETED";
const panel = "rounded-lg border border-border bg-surface p-5";

function RunCard({ run }: { run: Run }) {
  const t = run.totals;
  return <article className={panel}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-semibold">{run.item ? "Individual task "+run.item : run.baseline ? "High reasoning control" : (run.batch_size ?? 1)>1 ? "Batch of "+run.batch_size : "Routed worker"}</h3>
      <span className={complete(run) ? "text-pass" : "text-warn"}>{run.status}</span>
    </div>
    <p className="mt-1 text-sm text-secondary">{run.role} · {run.host === "native" ? "Suggested tier " : ""}{run.tier} · {run.signal}{run.host === "native" ? " · Native sub-agents" : ""}</p>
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
    <p>{run.cost != null ? "Estimated cost $"+run.cost.toFixed(4) : "Cost unavailable · configure model rates"}</p>
    {run.attempts.map(a => <div key={a.number} className="mt-4 border-t border-border pt-3 text-sm">
      <div className="flex items-center justify-between gap-2 font-medium">
        <span>Attempt {a.number} · {a.tier}</span>
        <span className={a.verified ? "text-pass" : "text-warn"}>{a.verified == null ? "Pending" : a.verified ? "Verified" : "Check failed"}</span>
      </div>
      <p className="mt-1 whitespace-pre-line text-secondary">{a.verification}</p>
      {a.reviewer && <p className="mt-2"><b>Review · {a.reviewer.tier}</b> {a.review}</p>}
      {a.worker && <details className="mt-2 text-xs text-muted"><summary className="cursor-pointer">Model and thread receipts</summary>
        {[a.worker,a.reviewer].map(c => c && <div className="mt-1 break-all font-mono" key={c.thread}>{c.model} · {c.tier} · {fmt(c.tokens)} tokens · {c.cost != null ? "$"+c.cost.toFixed(4) : "unpriced"} · {c.thread}</div>)}
      </details>}
    </div>)}
    {run.error && <p className="text-fail">{run.error}</p>}
    <p className="mt-4 text-xs leading-5 text-secondary">{run.events.join(" → ")}</p>
    <Link className="mt-3 block font-mono text-xs text-accent" to={"/traces?q="+encodeURIComponent(run.id)}>{run.id} ↗</Link>
  </article>;
}

export function EconomicsPage() {
  const [runs,setRuns] = useState<Run[]>([]);
  const [status,setStatus] = useState("Loading runs…");
  const [direct,setDirect] = useState<Direct[]>([]);
  const [query,setQuery] = useState("");
  const [kind,setKind] = useState("all");
  const [page,setPage] = useState(1);
  useEffect(() => {
    const ctrl = new AbortController();
    async function refresh() {
      try {
        const response = await fetch(orgDataUrl("/data/economics.json"), {cache:"no-store",signal:ctrl.signal});
        if (!response.ok) throw Error();
        const data = await response.json();
        setRuns(data);
        setStatus(data.length ? "" : "No routed tasks yet.");
        const ledger = await fetch(orgDataUrl("/data/usage.json"), {cache:"no-store",signal:ctrl.signal});
        if (!ledger.ok) throw Error();
        const usage = await ledger.json();
        setDirect(usage.rows.filter((row:Direct)=>row.stage === "direct"));
      } catch { if (!ctrl.signal.aborted) setStatus("Could not refresh execution data."); }
    }
    void refresh();
    const timer = setInterval(refresh,15000);
    return () => { clearInterval(timer); ctrl.abort(); };
  },[]);
  const routed = runs.filter(r => !r.baseline);
  const matched = routed.filter(r => r.saved != null);
  const saved = matched.reduce((sum,r) => sum + (r.saved ?? 0),0);
  const base = matched.reduce((sum,r) => sum + r.totals.total, saved);
  const done = routed.filter(complete);
  const closed = routed.filter(r => ["COMPLETED","BLOCKED","INVALIDATED","ERROR"].includes(r.status));
  const spend = closed.reduce((s,r) => s+(r.cost ?? 0),0);
  const stats = [
    ["Accepted", done.length+" / "+closed.length],
    ["First pass", done.filter(r => r.attempts.length===1).length+" / "+closed.length],
    ["Escalated", routed.filter(r => r.events.includes("ESCALATED")).length],
    ["Cost per accepted task", done.length && closed.every(r=>r.cost!=null) ? "$"+(spend/done.length).toFixed(4) : "Unpriced"],
  ];
  const directById = new Map<string,Direct>();
  for (const row of direct) {
    const old = directById.get(row.id);
    directById.set(row.id,old ? {
      ...old,...row,
      sessions:[...new Set([...old.sessions,...row.sessions])],
      tasks:[...new Set([...(old.tasks ?? []),...(row.tasks ?? [])])],
      workflow_run_ids:[...new Set([...(old.workflow_run_ids ?? []),...(row.workflow_run_ids ?? [])])],
      roles:[...new Set([...(old.roles ?? []),...(row.roles ?? [])])],
    } : row);
  }
  const workflowGroups = new Map<string,Direct[]>();
  const standalone:Direct[] = [];
  for (const row of directById.values()) {
    const ids = row.workflow_run_ids ?? [];
    if (ids.length === 1) workflowGroups.set(ids[0],[...(workflowGroups.get(ids[0]) ?? []),row]);
    else standalone.push(row);
  }
  const directHistory:HistoryItem[] = [
    ...[...workflowGroups.entries()].map(([workflowRunId,rows])=>{
      const title="Workflow run "+workflowRunId;
      const date=rows.map(row=>row.created).sort().at(-1) ?? "";
      const searchText=[workflowRunId,title,...rows.flatMap(row=>[row.id,...row.sessions,...(row.tasks ?? []),...(row.roles ?? [])])].join(" ");
      return {key:"workflow-"+workflowRunId,date,title,searchText,kind:"direct" as const,row:rows[0],rows,workflowRunId};
    }),
    ...standalone.map(row=>{
      const title=row.tasks?.join(" · ") || row.sessions.join(" · ") || "Direct session "+row.id.slice(-8);
      return {key:"direct-"+row.id,date:row.created,title,searchText:[title,row.id,...row.sessions,...(row.roles ?? []),...(row.workflow_run_ids ?? [])].join(" "),kind:"direct" as const,row,rows:[row]};
    }),
  ];
  const history:HistoryItem[] = [
    ...directHistory,
    ...routed.map(run => ({key:"run-"+run.id,date:run.created,title:run.task,searchText:run.task+" "+run.id,kind:"routed" as const,run})),
  ].filter(item => (kind === "all" || item.kind === kind) && (item.searchText).toLowerCase().includes(query.toLowerCase()))
   .sort((a,b)=>b.date.localeCompare(a.date));
  const safePage = Math.min(page, Math.max(1, Math.ceil(history.length/10)));
  return <Page title="Execution economics" lede="Review usage and task outcomes across direct sessions and routed work.">
    <TokenLedger />
    {status && <p>{status}</p>}
    <h2 className="mb-1 text-lg font-semibold">Routed work summary</h2>
    <p className="mb-3 text-sm text-secondary">These metrics cover reviewed routing runs. Direct sessions are listed in recent work below.</p>
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {stats.map(([name,value]) => <div key={name} className={panel}><div className="text-sm text-secondary">{name}</div><div className="mt-1 text-xl font-semibold">{value}</div></div>)}
    </div>
    <div className="my-5 rounded-lg bg-accent-tint p-5 text-accent-mid">
      <h2 className="text-lg font-semibold">{base ? fmt(Math.abs(saved))+" tokens "+(saved<0?"extra":"saved")+" ("+(100*Math.abs(saved)/base).toFixed(2)+"%)" : "Awaiting a completed pair"}</h2>
      <p className="text-sm">{matched.length} completed pairs · Input plus output, including cached input. Token differences do not imply equal billing differences.</p>
      <p className="text-sm">{matched.some(r=>r.cost_saved != null) ? "Estimated savings $" + matched.reduce((s,r)=>s+(r.cost_saved ?? 0),0).toFixed(4) + " across " + matched.filter(r=>r.cost_saved != null).length + " priced comparisons" : "Dollar savings unavailable until model rates are configured."}</p>
    </div>
    <div className="mb-4 flex flex-wrap items-end gap-3">
      <div className="mr-auto"><h2 className="text-lg font-semibold">Recent work</h2><p className="text-sm text-secondary">Direct turns and routed tasks, newest first. Expand an entry for details.</p></div>
      <label className="text-sm">Search <input className="ml-2 rounded-control border border-border p-2" value={query} onChange={e=>{setQuery(e.target.value);setPage(1);}} placeholder="Task or session ID" /></label>
      <label className="text-sm">Type <select className="ml-2 rounded-control border border-border p-2" value={kind} onChange={e=>{setKind(e.target.value);setPage(1);}}><option value="all">All work</option><option value="direct">Direct sessions</option><option value="routed">Routed tasks</option></select></label>
    </div>
    {history.slice((safePage-1)*10,safePage*10).map(item => item.row ? (() => {
      const receipts=item.rows ?? [item.row!];
      const measured=receipts.filter(receipt=>receipt.usage);
      const tokens=measured.reduce((total,receipt)=>total+(receipt.usage?.total ?? 0),0);
      const measuredLabel=measured.length ? fmt(tokens)+" measured tokens"+(measured.length<receipts.length ? " · measured only" : "") : "token usage Unavailable";
      const ambiguous=item.row!.workflow_run_ids && item.row!.workflow_run_ids.length>1 ? item.row!.workflow_run_ids : [];
      return <details key={item.key} className="mb-2 rounded-lg border border-border bg-surface p-4">
        <summary className="cursor-pointer"><span className="font-medium">{item.title}</span> <span className="text-sm text-secondary">· {item.workflowRunId ? "Workflow run "+item.workflowRunId : "Direct session"} · {new Date(item.date).toLocaleString()} · {receipts.length} unique receipt{receipts.length===1?"":"s"} · {measuredLabel}</span></summary>
        {item.workflowRunId && <p className="mt-2 text-xs text-muted">Feature workflow run {item.workflowRunId}</p>}
        {ambiguous.length>1 && <p className="mt-2 text-sm text-warn">Ambiguous receipt link: {ambiguous.join(", ")}. Kept as a standalone entry.</p>}
        <div className="mt-3 space-y-2">{receipts.map(receipt=><div key={receipt.id} className="rounded border border-border p-3">
          <p className="font-medium">{receipt.roles?.length ? receipt.roles.join(", ") : "Role unrecorded"} <span className="text-sm font-normal text-secondary">· {receipt.stage==="direct" ? "Direct receipt" : receipt.stage} · {new Date(receipt.created).toLocaleString()} · {receipt.status}</span></p>
          {receipt.tasks?.map(task=><p key={task} className="mt-1 text-sm text-secondary">{task}</p>)}
          <p className="mt-1 text-sm text-secondary">{receipt.usage ? fmt(receipt.usage.total)+" tokens" : "Token usage Unavailable"} · {receipt.status === "unavailable" ? "No token receipt collected" : (receipt.provider || "Unknown provider") + " · " + (receipt.model || "Unknown model") + " · " + (receipt.tier || "Unknown effort")} · {receipt.cost == null ? "Cost unavailable" : "Estimated $"+receipt.cost.toFixed(4)}</p>
          <p className="mt-1 break-all font-mono text-xs text-muted">{receipt.status === "unavailable" ? "Session" : "Turn"} {receipt.status === "unavailable" ? receipt.sessions.join(", ") || receipt.id : receipt.id}{receipt.sessions.length ? " · Sessions "+receipt.sessions.join(", ") : " · No linked harness session"}</p>
        </div>)}</div>
      </details>;
    })() : item.run && <details key={item.key} className="mb-2 rounded-lg border border-border bg-surface p-4"><summary className="cursor-pointer"><span className="font-medium">{item.title}</span> <span className="text-sm text-secondary">· Routed task · {new Date(item.date).toLocaleString()} · {item.run.status} · {fmt(item.run.totals.total)} tokens</span></summary>{(() => { const run=item.run!; return <section className="mt-4">
      <div className="mb-1 text-xs text-muted">{new Date(run.created).toLocaleString()}</div>
      <h2 className="mb-3 font-medium">{run.task}</h2>
      {run.saved != null && <div className="mb-3 rounded-control border border-border bg-surface p-4 text-sm">
        <b>{fmt(Math.abs(run.saved))} tokens {run.saved < 0 ? "extra" : "saved"} ({(100*Math.abs(run.saved)/(run.totals.total+run.saved)).toFixed(2)}%)</b>
        <span className="ml-3 text-secondary">{fmt(run.totals.total+run.saved)} {(run.batch_size ?? 1)>1 ? "individual" : "control"} → {fmt(run.totals.total)} routed</span>
        <div>{run.cost_saved == null ? "Dollar savings unavailable · configure all model rates" : "Estimated " + (run.cost_saved < 0 ? "extra cost $" : "savings $") + Math.abs(run.cost_saved).toFixed(4)}</div>
      </div>}
      {run.saved == null && <p className="mb-2 text-sm text-warn">Excluded from savings until both runs complete.</p>}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <RunCard run={run}/>
        <div className="space-y-3">{runs.filter(r => r.baseline && r.pair===run.pair).sort((a,b)=>(a.item??0)-(b.item??0)).map(r => <RunCard key={r.id} run={r}/>)}</div>
      </div>
    </section>; })()}</details>)}
    {!history.length && <p className="py-4 text-sm text-secondary">No work matches these filters.</p>}
    <PaginationBar total={history.length} page={safePage} pageSize={10} onPageChange={setPage} />
  </Page>;
}
