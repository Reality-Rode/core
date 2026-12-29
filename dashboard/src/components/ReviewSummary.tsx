import {useState} from "react";
import type {ReviewCohorts} from "@/lib/api";
import {reviewRate} from "@/lib/reviewMetrics";

const gates = [["review", "Code review"], ["test", "Testing"], ["security-review", "Security review"]] as const;

export function ReviewSummary({reviews}: {reviews?: ReviewCohorts}) {
  const [recent, setRecent] = useState(false);
  const group = recent ? reviews?.last_30_days : reviews?.all;
  return <section className="rounded-xl border border-border bg-surface p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold">How often does work come back?</h2>
      <select aria-label="Review request period" className="rounded-control border border-border bg-surface p-2 text-sm"
        value={recent ? "month" : "all"} onChange={e => setRecent(e.target.value === "month")}>
        <option value="all">All requests</option><option value="month">Last 30 days</option>
      </select>
    </div>
    <p className="my-2 text-sm text-secondary">Selected checkout only. First reviews exclude repairs. Coverage shows decisions per registered request.</p>
    {!!reviews?.unlinked && <p className="mb-2 text-sm text-warn">{reviews.unlinked} historical returns have no matching review request. They are excluded from all rates.</p>}
    {!group ? <p>Review data unavailable.</p> :
      !gates.some(([key]) => group[key].coverage.n || group[key].requests.canceled) ?
        <p className="text-sm">No review requests recorded in this period.</p> :
      <div className="grid gap-3 lg:grid-cols-3">{gates.map(([key, title]) => {
        const g = group[key], f = g.findings, r = g.requests;
        return <div className="rounded-lg border border-border p-4 text-sm tabular-nums" key={key}>
          <h3 className="font-semibold">{title}</h3>
          <p className="mt-2 text-secondary">Returned on first review</p>
          <p className="mb-3 text-xl font-semibold">{reviewRate(g.first)}</p>
          <dl className="space-y-1">
            {([["High severity", (g.unclassified_returns ? "≥ " : "") + reviewRate(g.high)],
              ["All rounds", reviewRate(g.all_rounds)], ["Coverage", reviewRate(g.coverage)],
              ["Returned twice or more", g.repeat_items]] as const).map(([label, value]) =>
              <div className="flex flex-wrap justify-between gap-x-2" key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
          </dl>
          {!!g.unclassified_returns && <p className="mt-2 text-warn">{g.unclassified_returns} first returns lack complete severity ratings.</p>}
          <details className="mt-3 border-t border-border pt-2 text-secondary">
            <summary className="cursor-pointer">Findings and requests</summary>
            <p className="mt-2">{f.high} high · {f.medium} medium · {f.low} low · {f.unknown} unknown</p>
            <p>{r.open} open · {r.canceled} canceled · {r.missing} missing · {r.conflict} conflicting · {r.invalid} invalid</p>
          </details>
        </div>;
      })}</div>}
  </section>;
}
