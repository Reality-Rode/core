import { createFileRoute, Link } from "@tanstack/react-router";
import { AppShell } from "@/components/shell";
import { CorrelationChart, Sparkline } from "@/components/charts";
import { PageHeader, Panel, useRows } from "@/components/ui";
import { failures, sparks } from "@/lib/data";
import { useUi } from "@/lib/store";

export const Route = createFileRoute("/correlation")({
  head: () => ({ meta: [{ title: "Correlation · Keel" }] }),
  component: CorrelationPage,
});

function CorrelationPage() {
  return (
    <AppShell>
      <Correlation />
    </AppShell>
  );
}

function Correlation() {
  const workspace = useUi((s) => s.workspace);
  const rows = useRows();
  const caught = failures.filter((row) => row.caught).length;

  return (
    <div className="mx-auto w-full max-w-screen-2xl px-6 py-6 md:px-8 md:py-8">
      <PageHeader
        title="Correlation"
        lede="Harness score against the verified production outcome, one point per task class. Points in red sit more than 12 points under the harness."
      />
      {workspace === "staging" ? (
        <p className="mb-4 text-sm text-secondary">
          This chart is production. Staging has no verified outcomes of its own.
        </p>
      ) : null}
      <Panel title="Harness vs verified outcome" source="Task classes · 25 Nov–24 Dec 2026 · production">
        <CorrelationChart />
      </Panel>
      <div className="mt-6 grid gap-6 md:grid-cols-2">
        <Panel title="Retrospective catch rate" source="Share of production failures the harness later caught · 30 days">
          <p className="num text-metric">73%</p>
          <p className="mt-1 text-sm text-pass">+4.1 pp versus the prior 30 days</p>
          <div className="mt-3">
            <Sparkline data={sparks.catch} />
          </div>
        </Panel>
        <Panel title="Judge calibration" source="Agreement between the judge and a human review · 30 days">
          <p className="num text-metric">0.81</p>
          <p className="mt-1 text-sm text-pass">Up from 0.64 at the start of the window</p>
          <div className="mt-3">
            <Sparkline data={sparks.calibration} />
          </div>
        </Panel>
      </div>
      <div className="mt-6">
        <Panel
          title="Known production failures"
          source={`${caught} of ${failures.length} caught retrospectively`}
          flush
        >
          <div className="overflow-x-auto">
            <table className="table-wide w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border text-kicker tracking-wide text-muted uppercase">
                  {["Failure", "Date", "Task", "Harness caught it", "Scorer", "Proposal"].map((col) => (
                    <th key={col} className={`${rows.cell} py-2 font-medium`}>
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {failures.map((row) => (
                  <tr key={row.id} className={`${rows.row} border-b border-border last:border-b-0`}>
                    <td className={`${rows.cell} num`}>
                      <Link to="/traces" search={{ id: row.traceId }} className="text-accent">
                        {row.id}
                      </Link>
                    </td>
                    <td className={`${rows.cell} text-secondary`}>{row.date}</td>
                    <td className={rows.cell}>{row.task}</td>
                    <td className={`${rows.cell} ${row.caught ? "text-pass" : "text-fail"}`}>
                      {row.caught ? "Yes" : "No"}
                    </td>
                    <td className={`${rows.cell} text-secondary`}>{row.scorer}</td>
                    <td className={`${rows.cell} num text-secondary`}>{row.proposal ?? "—"}</td>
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
