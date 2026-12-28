import { RecordType } from "./RecordType";
import { displayName, timeLabel } from "@/lib/displayNames";
import { orgDataUrl } from "@/lib/api";
import { useEffect, useState } from "react";
import { PaginationBar } from "@/components/ui";

type Usage = {input:number;cached:number;uncached:number;output:number;reasoning:number;other_output:number;total:number};
type Row = {
  id:string; parent?:string; sessions:string[]; created:string; stage:string;
  tasks?:string[]; workflow_run_ids?:string[]; roles?:string[];
  model:string|null; provider?:string|null; tier:string|null; attempt?:number; calls?:number; usage:Usage|null; status:string; cost:number|null; usage_status?:string;
};
type Ledger = { rows:Row[]; missing:string[]; pricing?: {provider:string; fetched_at:number; source:string}[] };
const fmt = (n:number) => n.toLocaleString("en-US");
const sum = (rows:Row[], key:keyof Usage = "total") =>
  rows.reduce((total,r) => total + (r.usage?.[key] ?? 0),0);
const usageSummary = (rows:Row[]) => {
  const measured = rows.filter(r=>r.usage);
  if (!measured.length) return "Unavailable · "+rows.length+" receipts";
  const unavailable = rows.length - measured.length;
  return fmt(sum(measured))+" measured tokens"+(unavailable ? " · measured only ("+unavailable+" unavailable)" : "")+" · "+rows.length+" receipts";
};

export function TokenLedger() {
  const [data,setData] = useState<Ledger>();
  const [error,setError] = useState(false);
  const [filter,setFilter] = useState("");
  const [page,setPage] = useState(1);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(orgDataUrl("/data/usage.json"),{cache:"no-store",signal:controller.signal});
        if (!response.ok) throw Error();
        setData(await response.json());
        setError(false);
      } catch { if (!controller.signal.aborted) setError(true); }
    }
    void load();
    const timer = setInterval(load,10000);
    return () => {clearInterval(timer); controller.abort();};
  },[]);
  if (!data) return <p>{error ? "Usage unavailable" : "Loading usage records…"}</p>;
  const workflowRuns = [...new Set(data.rows.flatMap(r=>r.workflow_run_ids ?? []))].sort();
  // Collapse duplicate receipt IDs before totals or rendering. Shared receipts
  // linked to multiple runs appear once in a separate ambiguity group.
  const uniqueById = new Map<string,Row>();
  for (const r of data.rows) {
    const old = uniqueById.get(r.id);
    if (!old) uniqueById.set(r.id,r);
    else uniqueById.set(r.id,{
      ...old,...r,
      sessions:[...new Set([...old.sessions,...r.sessions])],
      workflow_run_ids:[...new Set([...(old.workflow_run_ids ?? []),...(r.workflow_run_ids ?? [])])],
      roles:[...new Set([...(old.roles ?? []),...(r.roles ?? [])])],
    });
  }
  const uniqueRows = [...uniqueById.values()];
  const names = new Map<string,string>();
  for (const r of uniqueRows) for (const id of r.workflow_run_ids ?? []) {
    if (!names.has(id)) names.set(id,displayName({kind:"workflow", id, title:r.tasks?.[0], timestamp:r.created}) + " · " + (names.size+1));
  }
  const rows = filter === "__unlinked__" ? uniqueRows.filter(r=>!(r.workflow_run_ids?.length))
    : filter === "__ambiguous__" ? uniqueRows.filter(r=>(r.workflow_run_ids?.length ?? 0)>1)
    : filter ? uniqueRows.filter(r=>r.workflow_run_ids?.includes(filter)) : uniqueRows;
  const unavailableRows = rows.filter(r=>r.status==="unavailable" || r.usage_status==="unavailable");
  const unavailableNames = new Set(unavailableRows.flatMap(r=>r.sessions));
  const partial = rows.filter(r=>r.status!=="unavailable" && r.usage_status!=="unavailable" && (!r.usage || r.status==="incomplete")).length;
  const missingOther = filter ? 0 : data.missing.filter(name=>!unavailableNames.has(name)).length;
  const missing = unavailableRows.length + missingOther + partial;
  const measured = rows.filter(r=>r.usage && r.status!=="unavailable" && r.usage_status!=="unavailable");
  const measuredCost = measured.reduce((s,r)=>s+(r.cost ?? 0),0);
  const measuredPriced = measured.length > 0 && measured.every(r=>r.cost != null && r.status !== "incomplete");
  const retry = sum(measured.filter(r=>(r.attempt??1)>1));
  const grouped = new Map<string,{title:string;rows:Row[]}>();
  for (const r of rows) {
    const ids = r.workflow_run_ids ?? [];
    const key = ids.length > 1 ? "__ambiguous__" : ids.length === 1 ? ids[0] : "__unlinked__";
    const title = ids.length > 1 ? "Multiple workflow runs · receipt counted once" : ids.length === 1 ? names.get(ids[0]) ?? "Workflow" : "No linked workflow";
    const group = grouped.get(key) ?? {title,rows:[]};
    group.rows.push(r);
    grouped.set(key,group);
  }
  const groups = [...grouped.entries()].sort(([a],[b])=>a.localeCompare(b));
  const safePage = Math.min(page, Math.max(1, Math.ceil(groups.length / 10)));
  const pageGroups = groups.slice((safePage-1)*10,safePage*10);
  return <section className="mb-7 rounded-lg border border-border bg-surface p-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><RecordType kind="usage" compact /><h2 className="mt-1 text-lg font-semibold">Usage breakdown</h2></div>
      <select className="max-w-full rounded-control border border-border p-2 text-sm" aria-label="Filter usage breakdown only"
        value={filter} onChange={e=>{setFilter(e.target.value);setPage(1);}}>
        <option value="">All usage records</option>
        {workflowRuns.map(id=><option key={id} value={id}>{names.get(id)}</option>)}
        <option value="__ambiguous__">Receipts linked to multiple runs</option>
        <option value="__unlinked__">Unlinked / legacy rows</option>
      </select>
    </div>
    <p className="mt-1 text-sm text-secondary">This filter applies only to the usage breakdown. {measured.length} of {rows.length} usage records have measurements. Current runs include usage so far.</p>
    {(missing>0 || error) && <p role="status" className="mt-2 text-warn">{error ? "Refresh failed. Showing previous usage records. " : ""}{missing>0 && <>{unavailableRows.length} unavailable records · {missingOther} missing · {partial} incomplete. Figures cover measured work only.</>}</p>}
    <p className="mt-3 font-semibold">{measuredPriced ? "Estimated model charges $" + measuredCost.toFixed(4) + (missing ? " · measured work only" : "") : measured.length ? "Total cost unavailable. Prices or measurements are incomplete." : "Cost unavailable. No usage was measured."}</p>
    <details className="my-3 text-sm text-secondary">
      <summary className="cursor-pointer font-medium text-accent-mid">Usage units and pricing</summary>
      <p className="mt-2">Tokens measure text processed by a model. Each record counts once, including those linked to multiple workflows. Current model rates can differ from invoices, subscription charges and historical prices.</p>
      <p className="mt-1 text-xs">{Array.isArray(data.pricing) && data.pricing.length ? data.pricing.map(p=><span key={p.provider} className="mr-3"><a href={p.source} target="_blank" rel="noreferrer" className="text-accent underline">{p.provider}</a> updated {new Date(p.fetched_at*1000).toLocaleString()}{Date.now()/1000-p.fetched_at > 172800 ? " · stale" : ""}</span>) : "Published pricing unavailable."}</p>
      <div className="my-3 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {["total","direct","worker","reviewer"].map((stage,i)=>{
          const group=i ? measured.filter(r=>r.stage===stage) : measured;
          return <div key={stage}>{["Measured tokens","Direct sessions","Workers","Reviewers"][i]}
            <p className="text-lg font-semibold tabular-nums">{group.length ? fmt(sum(group)) : "No data"}</p>
          </div>;
        })}
      </div>
      {measured.length>0 && <p>Input {fmt(sum(measured,"input"))} includes {fmt(sum(measured,"cached"))} cached. Output {fmt(sum(measured,"output"))} includes {fmt(sum(measured,"reasoning"))} reasoning. Retries account for {fmt(retry)} tokens already counted.</p>}
    </details>
    <div className="max-h-[32rem] space-y-2 overflow-auto">
      {pageGroups.map(([key,group])=>{
        const roleGroups = new Map<string,Row[]>();
        for (const r of group.rows) {
          const role = r.roles?.length ? [...r.roles].sort().map(id=>displayName({id,role:id,kind:"role"})).join(" + ") : (r.stage === "direct" ? "Originating agent" : r.stage);
          roleGroups.set(role,[...(roleGroups.get(role) ?? []),r]);
        }
        return <details key={key} className="rounded border border-border p-3">
          <summary className="cursor-pointer font-medium"><RecordType kind="receipt" compact /> {group.title}<span className="ml-2 text-sm text-secondary">{usageSummary(group.rows)}</span></summary>
          {!key.startsWith("__") && <p className="mt-2 break-all text-xs text-muted">Workflow reference · {key}</p>}
          <div className="mt-3 space-y-2">{[...roleGroups.entries()].sort(([a],[b])=>a.localeCompare(b)).map(([role,receipts])=><details key={role} className="rounded bg-page p-2">
            <summary className="cursor-pointer text-sm">{role}<span className="ml-2 text-secondary">{usageSummary(receipts)}</span></summary>
            <table className="mt-2 w-full whitespace-nowrap text-right text-xs tabular-nums">
              <thead className="text-secondary"><tr>{["Session / turn","Recorded role · stage","Model · effort","Uncached","Cached","Reasoning","Other out","Total","Est. USD","Status"].map(h=><th className="p-1 first:text-left" key={h}>{h}</th>)}</tr></thead>
              <tbody>{receipts.map(r=><tr key={r.id} className="border-t border-border">
                <td className="p-1 text-left" title={r.id}>{r.sessions.join(", ") || r.id.slice(-8)}<div className="text-muted">{timeLabel(r.created)}</div>{(r.workflow_run_ids?.length ?? 0)>1 ? <div className="text-warn">Also linked to {r.workflow_run_ids?.filter(id=>id!==key).join(", ")}</div> : null}</td>
                <td className="p-1">{r.roles?.length ? r.roles.join(", ") : "Role unrecorded"} · {r.stage === "direct" ? "Originating agent" : r.stage} {r.attempt ? "#"+r.attempt : ""}</td>
                <td className="p-1">{r.status==="unavailable" ? "No token receipt" : (r.provider || "unknown provider") + " · " + (r.model || "unknown model") + " · " + (r.tier || "unknown effort")}</td>
                {(["uncached","cached","reasoning","other_output","total"] as const).map(k=><td key={k} className="p-1">{r.usage ? fmt(r.usage[k]) : "Unavailable"}</td>)}
                <td className="p-1">{r.cost != null ? "$"+r.cost.toFixed(4) : r.status==="unavailable" || !r.usage ? "Unavailable" : "Unpriced"}</td>
                <td className={r.status==="final" ? "p-1 text-pass" : "p-1 text-warn"}>{r.status==="unavailable" ? "Unavailable" : r.status}</td>
              </tr>)}</tbody>
            </table>
          </details>)}</div>
        </details>;
      })}
    </div>
    <PaginationBar total={groups.length} page={safePage} pageSize={10} onPageChange={setPage} />
  </section>;
}
