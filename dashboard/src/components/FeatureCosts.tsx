import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { sortFeatureUse, costLabel, coverage, featureTitle, featureUse, outside, shared, type Breakdown, type Membership } from "@/lib/featureUse";
import { timeLabel } from "@/lib/displayNames";
import { fieldClass, linkClass, projectsLink, roleName } from "./projects/shared";
import type { TokenLedgerData } from "./TokenLedger";

export const pricingNote = "Costs are estimates at public prices. Your plan may charge a different amount.";
type Amount = Omit<Breakdown, "roles">;
const tokens = (a: Amount) => a.measured ? a.tokens.toLocaleString() : "Not recorded";
const label = (id: string) => id === "Several roles" || id === "Role not recorded" ? id : roleName(id);

export function Figures({ value }: { value: Breakdown }) {
  if (!value.measured) return <span className="block">Sessions {value.sessions} · {coverage(value)}</span>;
  return <span className="block tabular-nums">
    Estimated cost {costLabel(value)} · Tokens {tokens(value)} · Sessions {value.sessions}
    <span className="block text-secondary">{coverage(value)}</span>
  </span>;
}

export function RoleCosts({ value }: { value: Breakdown & { shared?: Breakdown } }) {
  return <>
    {value.roles.length > 0 && <table className="my-3 w-full table-fixed text-right text-xs tabular-nums sm:text-sm [overflow-wrap:anywhere]">
      <caption className="sr-only">Recorded work by role</caption>
      <thead><tr><th className="text-left">Role</th><th>Sessions</th><th>Tokens</th><th>Estimated cost</th></tr></thead>
      <tbody>{value.roles.map(r => <tr key={r.role} className="border-t border-border">
        <th scope="row" className="py-2 text-left font-medium">{label(r.role)}</th>
        <td>{r.sessions}</td><td>{tokens(r)}</td><td>{costLabel(r)}</td>
      </tr>)}</tbody>
    </table>}
    {!!value.shared?.roles.length && <details className="my-2 rounded-control bg-page p-3">
      <summary className="cursor-pointer">{shared} (excluded from this total)<Figures value={value.shared} /></summary>
      <RoleCosts value={value.shared} />
    </details>}
  </>;
}

export function FeatureCosts({ features, ledger, scope }: {
  features: Membership[]; ledger: TokenLedgerData; scope: string;
}) {
  const [sort, setSort] = useState("cost");
  const report = useMemo(() => featureUse(features, ledger), [features, ledger]);
  const ordered = sortFeatureUse(report.features, sort);
  return <section aria-labelledby="feature-cost" className="mb-6 rounded-control border border-border bg-surface p-4 text-sm [overflow-wrap:anywhere]">
    <h2 id="feature-cost" className="text-lg font-semibold">Cost by feature</h2>
    <p className="text-secondary">{pricingNote} Shared work counts once below the features.</p>
    <p className="mt-2 font-semibold tabular-nums">All work · Estimated cost {costLabel(report.total)} · Tokens {tokens(report.total)}</p>
    <label className="my-3 block max-w-xs">Sort by
      <select className={fieldClass} value={sort} onChange={e => setSort(e.target.value)}>
        <option value="cost">Highest cost</option><option value="tokens">Most tokens</option>
        <option value="sessions">Most sessions</option><option value="activity">Latest activity</option>
      </select>
    </label>
    {ordered.map(row => <details key={row.feature.id} className="border-t border-border py-3">
      <summary className="cursor-pointer">
        <strong>{featureTitle(row.feature)}</strong> · Last activity {row.feature.last_activity ? timeLabel(row.feature.last_activity) : "not recorded"}
        <Figures value={row} />
        {row.priced > 0 && <span>Top roles by cost · {row.roles.filter(r => r.priced).slice(0, 2).map(r => label(r.role)).join(", ")}</span>}
      </summary>
      <RoleCosts value={row} />
      <Link className={linkClass} to={projectsLink(scope, { feature: row.feature.id })}>Open {row.feature.name}</Link>
    </details>)}
    {([[shared, report.shared], [outside, report.outside]] as const).map(([name, value]) =>
      <details key={name} className="border-t border-border py-3">
        <summary className="cursor-pointer"><strong>{name}</strong><Figures value={value} /></summary>
        <RoleCosts value={value} />
      </details>)}
  </section>;
}
