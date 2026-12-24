import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { AppShell } from "@/components/shell";
import { FleetChart, Sparkline } from "@/components/charts";
import { Delta, PageHeader, Panel, Segmented, StatusPill, useRows } from "@/components/ui";
import {
  RANGE_LABEL,
  fleetFor,
  kpis,
  proposals,
  sortedAgents,
  sparks,
  type Kpi,
} from "@/lib/data";
import { pct } from "@/lib/format";
import { useUi } from "@/lib/store";

export const Route = createFileRoute("/")({
  head: () => ({ meta: [{ title: "Overview · Keel" }] }),
  component: OverviewPage,
});

function OverviewPage() {
  return (
    <AppShell>
      <Overview />
    </AppShell>
  );
}

function deltaText(kpi: Kpi) {
  const sign = kpi.delta > 0 ? "+" : kpi.delta < 0 ? "−" : "";
  const abs = Math.abs(kpi.delta);
  const num = kpi.id === "cost" ? `$${abs.toFixed(3)}` : abs.toFixed(1);
  return `${sign}${num}${kpi.unit ? ` ${kpi.unit}` : ""}`;
}

function Overview() {
  const workspace = useUi((s) => s.workspace);
  const decisions = useUi((s) => s.decisions);
  const rows = useRows();
  const navigate = useNavigate();
  const [range, setRange] = useState<7 | 30 | 90>(30);
  const cards = kpis[workspace];
  const waiting = proposals.filter((item) => !decisions[item.id]);
  const series = fleetFor(workspace, range);

  return (
    <div className="mx-auto w-full max-w-screen-2xl px-6 py-6 md:px-8 md:py-8">
      <PageHeader
        title="Overview"
        lede="Verified outcomes for the fleet. A silent failure is a task the agent marked successful that production checks rejected."
        actions={
          <Segmented
            label="Chart range"
            value={String(range) as "7" | "30" | "90"}
            onChange={(value) => setRange(Number(value) as 7 | 30 | 90)}
            options={[
              { value: "7", label: "7d" },
              { value: "30", label: "30d" },
              { value: "90", label: "90d" },
            ]}
          />
        }
      />
      <p className="mb-3 text-kicker text-muted">
        Versus the prior 30 days · {workspace} · verified outcomes
      </p>
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {cards.map((kpi) => (
          <KpiCard key={kpi.id} kpi={kpi} />
        ))}
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-12">
        <Panel
          className="lg:col-span-8"
          title="Pass@3 by fleet"
          source={`Verified replays · ${RANGE_LABEL[range]}`}
          action={
            <Link to="/correlation" className="text-sm font-medium text-accent">
              Open correlation
            </Link>
          }
        >
          <FleetChart rows={series} />
        </Panel>
        <Panel
          className="lg:col-span-4"
          title="Proposals awaiting review"
          source={`${waiting.length} open`}
          flush
        >
          {waiting.length === 0 ? (
            <p className="px-4 py-6 text-sm text-secondary">Nothing waiting on review.</p>
          ) : (
            <ul>
              {waiting.map((item) => (
                <li key={item.id} className="border-b border-border last:border-b-0">
                  <Link
                    to="/knowledge"
                    search={{ doc: item.docId }}
                    className="block px-4 py-3 hover:bg-page"
                  >
                    <span className="block text-sm font-medium">{item.title}</span>
                    <span className="num mt-1 block text-kicker text-muted">
                      {item.sourceFailure} · {item.age}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
      <div className="mt-6">
        <Panel title="Agents by silent-failure rate" source="Trailing 7 days · production runs" flush>
          <div className="overflow-x-auto">
            <table className="table-wide w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border text-kicker tracking-wide text-muted uppercase">
                  {["Agent", "Framework", "Last run", "Verified", "Silent failures", "Status"].map((col) => (
                    <th key={col} className={`${rows.cell} py-2 font-medium`}>
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sortedAgents().map((agent) => (
                  <tr
                    key={agent.id}
                    className={`${rows.row} cursor-pointer border-b border-border last:border-b-0 hover:bg-page`}
                    onClick={() => navigate({ to: "/agents", search: { id: agent.id } })}
                  >
                    <td className={rows.cell}>
                      <Link to="/agents" search={{ id: agent.id }} className="font-medium">
                        {agent.name}
                      </Link>
                      <span className="mt-0.5 block text-kicker text-muted">{agent.team}</span>
                    </td>
                    <td className={`${rows.cell} text-secondary`}>{agent.framework}</td>
                    <td className={`${rows.cell} num text-secondary`}>{agent.runs[0]?.age}</td>
                    <td className={`${rows.cell} num`}>{pct(agent.verified)}</td>
                    <td className={`${rows.cell} num`}>
                      {pct(agent.silent)}
                      <span className="text-muted"> · {agent.silentCount}</span>
                    </td>
                    <td className={rows.cell}>
                      <StatusPill status={agent.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </div>
  );
}

function KpiCard({ kpi }: { kpi: Kpi }) {
  const body = (
    <>
      <p className="text-kicker tracking-wide text-muted uppercase">{kpi.label}</p>
      <p className="num mt-2 text-metric tracking-tight">{kpi.value}</p>
      <div className="mt-1">
        <Delta delta={kpi.delta} goodWhenUp={kpi.goodWhenUp} text={deltaText(kpi)} />
      </div>
      <div className="mt-3">
        <Sparkline data={sparks[kpi.spark]} />
      </div>
    </>
  );
  const className = "block border border-border bg-surface p-4 hover:bg-page";
  if (kpi.href === "/correlation") {
    return (
      <Link to="/correlation" className={className}>
        {body}
      </Link>
    );
  }
  return (
    <Link to="/evals" className={className}>
      {body}
    </Link>
  );
}
