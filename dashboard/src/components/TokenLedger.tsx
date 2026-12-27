import { useEffect, useState } from "react";
import { PaginationBar } from "@/components/ui";

type Usage = {input:number;cached:number;uncached:number;output:number;reasoning:number;other_output:number;total:number};
type Row = {
  id:string; parent?:string; sessions:string[]; created:string; stage:string;
  model:string|null; provider?:string|null; tier:string|null; attempt?:number; calls?:number; usage:Usage|null; status:string; cost:number|null; usage_status?:string;
};
type Ledger = { rows:Row[]; missing:string[]; pricing?: {provider:string; fetched_at:number; source:string}[] };
const fmt = (n:number) => n.toLocaleString("en-US");
const sum = (rows:Row[], key:keyof Usage = "total") =>
  rows.reduce((total,r) => total + (r.usage?.[key] ?? 0),0);

export function TokenLedger() {
  const [data,setData] = useState<Ledger>();
  const [error,setError] = useState(false);
  const [filter,setFilter] = useState("");
  const [page,setPage] = useState(1);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch("/data/usage.json",{cache:"no-store",signal:controller.signal});
        if (!response.ok) throw Error();
        setData(await response.json());
        setError(false);
      } catch { if (!controller.signal.aborted) setError(true); }
    }
    void load();
    const timer = setInterval(load,10000);
    return () => {clearInterval(timer); controller.abort();};
  },[]);
  if (!data) return <p>{error ? "Usage unavailable" : "Reading token receipts…"}</p>;
  const direct = data.rows.filter(r=>r.stage==="direct");
  const rows = filter ? data.rows.filter(r=>r.id===filter || r.parent===filter) : data.rows;
  const unavailableRows = rows.filter(r=>r.status==="unavailable" || r.usage_status==="unavailable");
  const unavailableNames = new Set(unavailableRows.flatMap(r=>r.sessions));
  const partial = rows.filter(r=>r.status!=="unavailable" && r.usage_status!=="unavailable" && (!r.usage || r.status==="incomplete")).length;
  const missingOther = filter ? 0 : data.missing.filter(name=>!unavailableNames.has(name)).length;
  const missing = unavailableRows.length + missingOther + partial;
  const measured = rows.filter(r=>r.usage && r.status!=="unavailable");
  const measuredCost = measured.reduce((s,r)=>s+(r.cost ?? 0),0);
  const measuredPriced = measured.length > 0 && measured.every(r=>r.cost != null && r.status !== "incomplete");
  const retry = sum(rows.filter(r=>(r.attempt??1)>1));
  const safePage = Math.min(page, Math.max(1, Math.ceil(rows.length / 10)));
  return <section className="mb-7 rounded-lg border border-border bg-surface p-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-lg font-semibold">Usage breakdown</h2>
      <select className="max-w-full rounded-control border border-border p-2 text-sm" aria-label="Usage scope"
        value={filter} onChange={e=>{setFilter(e.target.value);setPage(1);}}>
        <option value="">Workspace · all measured runs</option>
        {direct.map(r=><option key={r.id} value={r.id}>{r.sessions.join(", ") || r.id.slice(-8)} · {new Date(r.created).toLocaleString()}</option>)}
      </select>
    </div>
    <p className="mt-1 text-sm text-secondary">Each originating turn counts once, even across multiple sessions. Live counters include work reported so far.</p>
    <p className="mt-1 text-sm text-secondary">Estimates use current published provider rates. Subscription billing, service tiers, cache writes, context length and historical rates may differ.</p>
    <p className="mt-1 text-xs text-secondary">{Array.isArray(data.pricing) && data.pricing.length ? data.pricing.map(p=><span key={p.provider} className="mr-3"><a href={p.source} target="_blank" rel="noreferrer" className="text-accent underline">{p.provider}</a> updated {new Date(p.fetched_at*1000).toLocaleString()}{Date.now()/1000-p.fetched_at > 172800 ? " · stale" : ""}</span>) : "Published pricing unavailable."}</p>
    {(missing>0 || error) && <p className="mt-2 text-warn">{error ? "Refresh failed. Showing previous receipts." : "Token telemetry unavailable for "+unavailableRows.length+" session"+(unavailableRows.length===1?"":"s")+(missingOther+partial ? " · "+(missingOther+partial)+" missing or partial receipts" : "")+". Totals and cost cover measured runs only."}</p>}
    <div className="my-4 grid grid-cols-2 gap-4 border-y border-border py-4 lg:grid-cols-4">
      {["total","direct","worker","reviewer"].map((stage,i)=><div key={stage}>
        <div className="text-sm text-secondary">{["Measured tokens","Originating agent","Workers","Reviewers"][i]}</div>
        <div className="text-xl font-semibold tabular-nums">{measured.length || !rows.length ? fmt(sum(i ? rows.filter(r=>r.stage===stage) : rows)) : "Unavailable"}</div>
      </div>)}
    </div>
    <p className="mb-3 text-sm">Input {fmt(sum(rows,"input"))} ({fmt(sum(rows,"cached"))} cached) · Output {fmt(sum(rows,"output"))} ({fmt(sum(rows,"reasoning"))} reasoning) · Retries included {fmt(retry)}</p>
    <p className="mb-3 text-sm">{measuredPriced ? "Estimated cost $" + measuredCost.toFixed(4) + (unavailableRows.length ? " · measured runs only ("+unavailableRows.length+" with token usage unavailable)" : missingOther+partial ? " · measured runs only" : "") : measured.length ? "Total cost unavailable · missing rates" : "Cost unavailable · no token usage collected"}</p>
    <div className="max-h-80 overflow-auto">
      <table className="w-full whitespace-nowrap text-right text-sm tabular-nums">
        <thead className="sticky top-0 bg-page text-xs text-secondary"><tr>
          {["Session / turn","Stage","Model · effort","Uncached in","Cached in","Reasoning","Other out","Total","Est. USD","Status"].map(h=><th className="p-2 first:text-left" key={h}>{h}</th>)}
        </tr></thead>
        <tbody>{rows.slice((safePage-1)*10,safePage*10).map(r=><tr key={r.id} className="border-b border-border">
          <td className="p-2 text-left" title={r.id}>{r.sessions.join(", ") || r.id.slice(-8)}<div className="text-xs text-muted">{new Date(r.created).toLocaleString()}</div></td>
          <td className="p-2">{r.stage === "direct" ? "Originating agent" : r.stage} {r.attempt ? "#"+r.attempt : ""}</td>
          <td className="p-2">{r.status==="unavailable" ? "No token receipt" : (r.provider || "unknown provider") + " · " + (r.model || "unknown model") + " · " + (r.tier || "unknown effort")}</td>
          {(["uncached","cached","reasoning","other_output","total"] as const).map(k=><td key={k} className="p-2">{r.usage ? fmt(r.usage[k]) : "Unavailable"}</td>)}
          <td className="p-2">{r.cost != null ? "$"+r.cost.toFixed(4) : r.status==="unavailable" || !r.usage ? "Unavailable" : "Unpriced"}</td>
          <td className={r.status==="final" ? "p-2 text-pass" : "p-2 text-warn"}>{r.status==="unavailable" ? "Unavailable" : r.status}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <PaginationBar total={rows.length} page={safePage} pageSize={10} onPageChange={setPage} />
  </section>;
}
