import { Link } from "react-router-dom";
import { comparedCost, dollars, summarizeEfficiency, type ReviewedRun } from "@/lib/efficiency";
import { RecordType, typeClass } from "./RecordType";

type Summary = ReturnType<typeof summarizeEfficiency>;

/** Summarizes during its own render, so a bad record fails only the enclosing panel. */
export function ReviewedEfficiency({runs, compact}: {runs: ReviewedRun[]; compact?: boolean}) {
  return <EfficiencySummary summary={summarizeEfficiency(runs)} compact={compact}/>;
}

export function EfficiencySummary({summary: s, compact = false}: {summary: Summary; compact?: boolean}) {
  const stats = [
    ["Finished", s.completed + " of " + s.closed, "closed runs"],
    ["Finished on the first try", s.firstAttempt + " of " + s.closed, "closed runs"],
    ["Needed another attempt", s.repeated + " of " + s.closed, s.unknownAttempts ? s.unknownAttempts + " missing attempt counts" : "closed runs"],
    ["Cost per completed run", s.costPerCompleted == null ? "Unavailable" : dollars(s.costPerCompleted),
      s.pricedClosed + " of " + s.closed + " runs priced"],
  ];
  return <section className={"rounded-xl border border-border bg-surface p-5 border-l-4 border-l-[var(--rr-edge)] "+typeClass("cost")}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <RecordType kind="cost" compact />
      {compact && <Link className="text-sm font-medium text-accent-mid underline" to="/economics">Explore costs</Link>}
    </div>
    <h2 className="mt-3 text-lg font-semibold">How efficient was reviewed work?</h2>
    {!s.closed ? <p className="mt-2 text-sm text-secondary">No reviewed runs have closed yet. Direct sessions are tracked separately.</p> : <>
      <dl className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {stats.map(([label,value,hint])=><div key={label} className="border-l-2 border-border pl-3">
          <dt className="text-sm text-secondary">{label}</dt>
          <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
          <dd className="text-sm text-secondary">{hint}</dd>
        </div>)}
      </dl>
      <div className="mt-5 flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-border pt-4">
        <strong>{s.matched ? comparedCost(s.costSaved) : "No completed comparison"}</strong>
        <span className="text-sm text-secondary">{s.matched} of {s.completed} completed runs had matching alternatives · {s.pricedMatches} comparisons priced</span>
      </div>
      {s.matched>0 && <p className="mt-1 text-sm text-secondary">The estimate covers priced comparisons only. These results cannot predict savings for the whole organization.</p>}
      <details className="mt-3 text-sm text-secondary" open={!compact || undefined}>
        <summary className="cursor-pointer font-medium text-accent-mid">How we counted costs and attempts</summary>
        <p className="mt-2">Each reviewed run counts once, even a batch of several items. Closed runs include completed, blocked, invalidated and errored runs. Direct sessions and comparison runs are excluded.</p>
        <p className="mt-1">We divide estimated model charges for all closed runs, including unsuccessful work, reviews and retries, by completed runs. This requires every closed run to have a price and at least one completion. Completion here does not establish independent verification.</p>
        {s.tokensSaved !== null && <p className="mt-1">{s.tokensSaved === 0 ? "No change in text usage" : Math.abs(s.tokensSaved).toLocaleString() + (s.tokensSaved > 0 ? " fewer" : " more") + " tokens"} across {s.matched} comparisons. Tokens measure text processed. Model rates and caching can change the price even when usage falls.</p>}
      </details>
    </>}
  </section>;
}
