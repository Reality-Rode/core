import { createFileRoute, Link } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { AppShell } from "@/components/shell";
import { PageHeader, fieldClass } from "@/components/ui";
import {
  GATE_LABEL,
  SCORERS,
  agentById,
  agents,
  caseRuns,
  cellsFor,
  evalCases,
  evalSuites,
  scorerRate,
  type Cell,
  type EvalCase,
  type ScorerKey,
  type Suite,
} from "@/lib/data";
import { cn } from "@/lib/cn";
import { duration, money, pct, signedPp } from "@/lib/format";
import { useUi, type Gates } from "@/lib/store";

export const Route = createFileRoute("/evals")({
  head: () => ({ meta: [{ title: "Evals · Keel" }] }),
  component: EvalsPage,
});

function EvalsPage() {
  return (
    <AppShell>
      <Evals />
    </AppShell>
  );
}

function Evals() {
  const gates = useUi((s) => s.gates);
  const [suiteId, setSuiteId] = useState(evalSuites[0]?.id ?? "r4");
  const [tag, setTag] = useState("all");
  const [fault, setFault] = useState("all");
  const [agent, setAgent] = useState("all");
  const [picked, setPicked] = useState<{ caseId: string; key: ScorerKey } | null>({
    caseId: "c-past-window",
    key: "knowledge",
  });

  const suite = evalSuites.find((item) => item.id === suiteId) ?? evalSuites[0];
  const filtered = evalCases.filter((item) => {
    if (tag !== "all" && !item.tags.includes(tag)) return false;
    if (fault !== "all" && item.fault !== fault) return false;
    if (agent !== "all" && item.agentId !== agent) return false;
    return true;
  });

  const report = useMemo(() => gateReport(suite, gates, evalCases), [suite, gates]);
  const activeCase = filtered.find((item) => item.id === picked?.caseId) ?? filtered[0];
  const activeKey = picked?.key ?? "knowledge";
  const activeCell = activeCase ? cellsFor(suite.mode, activeCase)[activeKey] : "unscored";

  return (
    <div className="mx-auto w-full max-w-screen-2xl px-6 py-6 md:px-8 md:py-8">
      <PageHeader
        title="Evals"
        lede="The suite the CI gate reads. A red cell is a case the scorer rejected, not a decoration."
      />
      <div
        className={cn(
          "flex flex-wrap items-center gap-x-4 gap-y-1 border px-4 py-3",
          report.failing ? "border-fail bg-fail-tint" : "border-pass bg-pass-tint",
        )}
      >
        <span className={cn("size-2 rounded-full", report.failing ? "bg-fail" : "bg-pass")} aria-hidden />
        <span className={cn("text-sm font-medium", report.failing ? "text-fail" : "text-pass")}>
          {report.failing ? "Failing" : "Passing"}
        </span>
        <span className="num text-sm">main@{suite.sha}</span>
        <span className="text-sm text-secondary">{report.reason}</span>
      </div>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="block">
          <span className="text-kicker tracking-wide text-muted uppercase">Run</span>
          <select className={`${fieldClass} mt-1 w-48`} value={suite.id} onChange={(event) => setSuiteId(event.target.value)}>
            {evalSuites.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <Chip k="Eval suite" v={suite.suite} />
        <Chip k="Knowledge" v={suite.knowledge} />
        <Chip k="Agent" v={suite.agent} />
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        <Filter label="Tag" value={tag} onChange={setTag} options={["all", "refunds", "billing", "orders", "escalation"]} />
        <Filter label="Fault" value={fault} onChange={setFault} options={["all", "none", "silent-success", "tool-error", "policy", "stale-rule"]} />
        <Filter
          label="Agent"
          value={agent}
          onChange={setAgent}
          options={["all", ...agents.map((item) => item.id)]}
          labels={Object.fromEntries(agents.map((item) => [item.id, item.name]))}
        />
      </div>
      <div className="mt-4 overflow-x-auto border border-border bg-surface">
        <table className="table-wide w-full text-left text-sm">
          <thead>
            <tr className="border-b border-border text-kicker tracking-wide text-muted uppercase">
              <th className="sticky left-0 bg-surface px-3 py-2 font-medium">Case</th>
              {SCORERS.map((scorer) => (
                <th key={scorer.key} className="px-2 py-2 text-center font-medium">
                  {scorer.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-6 text-secondary">
                  No cases match these filters.
                </td>
              </tr>
            ) : (
              filtered.map((item) => {
                const cells = cellsFor(suite.mode, item);
                return (
                  <tr key={item.id} className="border-b border-border last:border-b-0">
                    <th className="sticky left-0 bg-surface px-3 py-2 text-left font-medium">
                      {item.name}
                      <span className="mt-0.5 block text-kicker font-normal text-muted">
                        {agentById(item.agentId)?.name} · {item.fault === "none" ? "no seeded fault" : item.fault}
                      </span>
                    </th>
                    {SCORERS.map((scorer) => {
                      const cell = cells[scorer.key];
                      const on = activeCase?.id === item.id && activeKey === scorer.key;
                      return (
                        <td key={scorer.key} className="p-1">
                          <button
                            type="button"
                            onClick={() => setPicked({ caseId: item.id, key: scorer.key })}
                            className={cn(
                              "flex h-9 w-full items-center justify-center text-xs font-medium",
                              cell === "pass" && "bg-pass-tint text-pass",
                              cell === "fail" && "bg-fail-tint text-fail",
                              cell === "unscored" && "bg-page text-muted",
                              on && "outline-2 outline-offset-2 outline-accent",
                            )}
                          >
                            {cell === "pass" ? "Pass" : cell === "fail" ? "Fail" : "—"}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-kicker text-muted">Gray cells were not scored on this run. Source: eval suite {suite.suite}.</p>
      {activeCase ? <Drill item={activeCase} scorer={activeKey} cell={activeCell} /> : null}
    </div>
  );
}

function Drill({ item, scorer, cell }: { item: EvalCase; scorer: ScorerKey; cell: Cell }) {
  const runs = caseRuns(item, cell);
  return (
    <section className="mt-4 border border-border bg-surface">
      <header className="border-b border-border px-4 py-3">
        <h2 className="text-sm font-medium">
          {item.name} · {GATE_LABEL[scorer]}
        </h2>
        <p className="mt-1 text-sm text-secondary">
          {cell === "unscored"
            ? "This dimension was not scored. Replays below are exploratory."
            : cell === "pass"
              ? "The case passed. Replays still disagree at the edges."
              : "The case failed. Open a replay to see the trace."}
        </p>
      </header>
      <div className="overflow-x-auto">
        <table className="table-narrow w-full text-left text-sm">
          <thead>
            <tr className="border-b border-border text-kicker tracking-wide text-muted uppercase">
              {["Replay", "Result", "Latency", "Cost", "Trace"].map((col) => (
                <th key={col} className="px-4 py-2 font-medium">
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={run.id} className="h-12 border-b border-border last:border-b-0">
                <td className="num px-4">{run.id}</td>
                <td className={cn("px-4", run.pass ? "text-pass" : "text-fail")}>{run.pass ? "Pass" : "Fail"}</td>
                <td className="num px-4">{duration(run.latencyMs)}</td>
                <td className="num px-4">{money(run.cost)}</td>
                <td className="px-4">
                  {run.traceId ? (
                    <Link to="/traces" search={{ id: run.traceId }} className="text-accent">
                      {run.traceId}
                    </Link>
                  ) : (
                    <span className="text-muted">Replay only</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Chip({ k, v }: { k: string; v: string }) {
  return (
    <p className="border border-border bg-surface px-3 py-1.5">
      <span className="block text-kicker tracking-wide text-muted uppercase">{k}</span>
      <span className="num text-sm">{v}</span>
    </p>
  );
}

function Filter({
  label,
  value,
  onChange,
  options,
  labels,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: string[];
  labels?: Record<string, string>;
}) {
  return (
    <label className="block">
      <span className="text-kicker tracking-wide text-muted uppercase">{label}</span>
      <select className={`${fieldClass} mt-1 w-40`} value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map((option) => (
          <option key={option} value={option}>
            {labels?.[option] ?? option}
          </option>
        ))}
      </select>
    </label>
  );
}

function gateReport(suite: Suite, gates: Gates, cases: EvalCase[]) {
  const previous = evalSuites.find((item) => item.id !== suite.id && item.mode === "green") ?? evalSuites[1];
  const misses: string[] = [];
  (Object.keys(gates) as ScorerKey[]).forEach((key) => {
    const rate = scorerRate(cases, key, suite.mode);
    if (rate == null) return;
    if (rate + 1e-9 < gates[key]) {
      const prev = previous ? scorerRate(cases, key, previous.mode) : null;
      const delta = prev == null ? "" : ` · ${signedPp((rate - prev) * 100, 0)} pp vs ${previous.label}`;
      misses.push(`${GATE_LABEL[key]} ${pct(rate, 0)} is under the ${pct(gates[key], 0)} gate${delta}`);
    }
  });
  if (!misses.length) {
    return { failing: false, reason: "All scored dimensions are inside the gate." };
  }
  return { failing: true, reason: misses.join(". ") + "." };
}
