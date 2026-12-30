import type { JobOutcomes } from "@/lib/api";
import { RecordType, typeClass } from "./RecordType";

export function JobSummary({outcomes: o}: {outcomes?: JobOutcomes | null}) {
  return <section className={"rr-overview-job rounded-xl border border-border bg-surface p-5 border-l-4 border-l-[var(--rr-edge)] "+typeClass("job")}>
    <RecordType kind="job" compact />
    <h2 className="mt-3 text-lg font-semibold">Did the work achieve its goal?</h2>
    {!o || !o.expected ? <>
      <p className="my-2 text-2xl font-semibold">Unknown</p>
      <p className="text-sm text-secondary">{o ? "No jobs were registered for independent checking." : "This snapshot has no job verification data."} Recorded runs alone cannot tell us how many jobs succeeded.</p>
      <details className="mt-4 text-sm"><summary className="cursor-pointer font-medium text-accent-mid">How to measure this</summary>
        <p className="mt-2">Register each expected job and its version. Have a separate reader confirm what changed for that version. Record any required owner decision separately.</p>
      </details>
    </> : <>
      <p className="my-2 text-2xl font-semibold tabular-nums">{o.verified} of {o.expected} jobs verified</p>
      <p className="text-sm text-secondary">Verification requires both a policy pass and an independently confirmed result. The owner decides separately whether to approve it.</p>
      <dl className="my-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {([
          ["verified", "Verified", o.verified],
          ["failed", "Failed", o.failed],
          ["pending", "Pending", o.pending],
          ["missing", "Missing run", o.missing],
        ] as const).map(([outcome, label, value]) => (
          <div key={outcome} className="rounded-lg bg-page p-2.5">
            <dt className="text-sm text-secondary">{label}</dt>
            <dd className="text-lg font-semibold" data-outcome={outcome}>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-sm">{o.labeled} of {o.expected} jobs have an independent observation.</p>
      {o.jobs.length ? <details className="mt-3 text-sm"><summary className="cursor-pointer font-medium text-accent-mid">Inspect job evidence ({o.jobs.length})</summary>
        {o.jobs.map(j=><article key={j.number} className="mt-3 border-t border-border pt-3">
          <strong>Job {j.number} · {j.status === "missing" ? "missing run" : j.status}</strong>
          <dl className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[["Policy", j.policy],["Worker report",j.declared],["Independent check",j.effect],["Owner approval",j.approval]].map(([name,value])=>
              <div key={name}><dt className="text-secondary">{name}</dt><dd>{value.replaceAll("_"," ")}</dd></div>)}
          </dl>
          {j.reason && <p className="mt-1 text-secondary">{j.reason.replaceAll("_"," ")}</p>}
        </article>)}
      </details> : <p className="text-sm text-secondary">Individual job evidence unavailable.</p>}
    </>}
    {o && o.invalid_rows>0 && <p className="mt-3 text-sm text-warn">Excluded {o.invalid_rows} invalid records. Check the source before interpreting the counts.</p>}
  </section>;
}
