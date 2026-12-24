import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { AppShell } from "@/components/shell";
import { EmptyLine, Segmented, StatusPill, useRows } from "@/components/ui";
import { agentById, dependencies, sortedAgents, type DepNode } from "@/lib/data";
import { cn } from "@/lib/cn";
import { duration, money, pct } from "@/lib/format";

type Search = { id?: string; dep?: string };

export const Route = createFileRoute("/agents")({
  validateSearch: (search: Record<string, unknown>): Search => {
    const out: Search = {};
    if (typeof search.id === "string" && search.id) out.id = search.id;
    if (typeof search.dep === "string" && search.dep) out.dep = search.dep;
    return out;
  },
  head: () => ({ meta: [{ title: "Agents · Keel" }] }),
  component: AgentsPage,
});

function AgentsPage() {
  return (
    <AppShell>
      <Agents />
    </AppShell>
  );
}

type Pane = "fleet" | "work" | "detail";

function Agents() {
  const search = Route.useSearch();
  const navigate = useNavigate();
  const rows = useRows();
  const [pane, setPane] = useState<Pane>("fleet");
  const ordered = sortedAgents();
  const selected = agentById(search.id ?? "") ?? ordered[0];
  if (!selected) return null;
  const nodes = dependencies[selected.id] ?? [];
  const activeDep = nodes.some((node) => node.id === search.dep) ? search.dep : undefined;
  const runs = selected.runs.filter((run) => !activeDep || run.deps.includes(activeDep));
  const groups = groupBy(ordered, (agent) => agent.team);

  function selectAgent(id: string) {
    navigate({ to: "/agents", search: { id } });
    setPane("work");
  }

  function selectDep(id: string) {
    navigate({
      to: "/agents",
      search: { id: selected.id, dep: activeDep === id ? undefined : id },
    });
    setPane("work");
  }

  return (
    <div className="flex flex-col lg:h-full lg:overflow-hidden">
      <header className="flex flex-wrap items-end justify-between gap-3 border-b border-border px-6 py-4 md:px-8">
        <div>
          <h1 className="text-xl font-medium tracking-tight">Agents</h1>
          <p className="mt-1 max-w-2xl text-sm text-secondary">
            {selected.name} is a first-class fleet member, not a pile of traces. {selected.description}
          </p>
        </div>
        <div className="lg:hidden">
          <Segmented
            label="Agent panes"
            value={pane}
            onChange={setPane}
            options={[
              { value: "fleet", label: "Fleet" },
              { value: "work", label: "Runs" },
              { value: "detail", label: "Detail" },
            ]}
          />
        </div>
      </header>
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row lg:overflow-hidden">
        <aside className={cn("border-border lg:w-64 lg:overflow-y-auto lg:border-r", pane !== "fleet" && "hidden lg:block")}>
          {Array.from(groups.entries()).map(([team, list]) => (
            <div key={team}>
              <p className="px-4 pt-4 pb-1 text-kicker tracking-wide text-muted uppercase">{team}</p>
              <ul>
                {list.map((agent) => {
                  const on = agent.id === selected.id;
                  return (
                    <li key={agent.id}>
                      <button
                        type="button"
                        onClick={() => selectAgent(agent.id)}
                        className={cn(
                          "flex w-full items-center gap-2 px-4 text-left",
                          rows.row,
                          on ? "bg-accent-tint" : "hover:bg-page",
                        )}
                      >
                        <span
                          className={cn(
                            "size-2 shrink-0 rounded-full",
                            agent.status === "healthy" && "bg-pass",
                            agent.status === "degraded" && "bg-warn",
                            agent.status === "failing" && "bg-fail",
                          )}
                          aria-hidden
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm font-medium">{agent.name}</span>
                          <span className="num block text-kicker text-muted">{pct(agent.silent)} silent</span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </aside>
        <section className={cn("min-w-0 flex-1 lg:overflow-y-auto", pane !== "work" && "hidden lg:block")}>
          <div className="border-b border-border px-4 py-3">
            <div className="mb-2 flex items-baseline justify-between gap-3">
              <h2 className="text-sm font-medium">What it calls</h2>
              <p className="text-kicker text-muted">p95 and error rate · trailing 7 days</p>
            </div>
            <div className="overflow-x-auto">
              <div className="flex min-w-max items-center py-1">
                {nodes.map((node, index) => (
                  <div key={node.id} className="flex items-center">
                    {index > 0 ? <span className="h-px w-5 bg-border-strong" aria-hidden /> : null}
                    <DepButton node={node} on={activeDep === node.id} onSelect={() => selectDep(node.id)} />
                  </div>
                ))}
              </div>
            </div>
            {activeDep ? (
              <button
                type="button"
                className="mt-2 text-sm font-medium text-accent"
                onClick={() => navigate({ to: "/agents", search: { id: selected.id } })}
              >
                Clear dependency filter
              </button>
            ) : null}
          </div>
          {runs.length === 0 ? (
            <EmptyLine>No runs call this dependency.</EmptyLine>
          ) : (
            <div className="overflow-x-auto">
              <table className="table-mid w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-border text-kicker tracking-wide text-muted uppercase">
                    {["When", "Run", "Verdict", "Duration", "Cost"].map((col) => (
                      <th key={col} className={`${rows.cell} py-2 font-medium`}>
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => (
                    <tr key={run.id} className={`${rows.row} border-b border-border last:border-b-0 hover:bg-page`}>
                      <td className={`${rows.cell} num text-secondary`}>{run.age}</td>
                      <td className={rows.cell}>
                        <Link to="/traces" search={{ id: run.id }} className="font-medium">
                          {run.title}
                        </Link>
                        <span className="num mt-0.5 block text-kicker text-muted">{run.id}</span>
                      </td>
                      <td className={rows.cell}>
                        <span className={run.silent ? "text-fail" : run.verdict === "pass" ? "text-pass" : "text-secondary"}>
                          {run.silent ? "Silent failure" : run.verdict === "pass" ? "Pass" : "Fail"}
                        </span>
                      </td>
                      <td className={`${rows.cell} num`}>{duration(run.durationMs)}</td>
                      <td className={`${rows.cell} num`}>{money(run.cost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        <aside className={cn("border-border lg:w-80 lg:overflow-y-auto lg:border-l", pane !== "detail" && "hidden lg:block")}>
          <div className="space-y-5 px-4 py-4">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-sm font-medium">{selected.name}</h2>
              <StatusPill status={selected.status} />
            </div>
            <p className="text-sm text-secondary">{selected.description}</p>
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <div>
                <dt className="text-kicker tracking-wide text-muted uppercase">Framework</dt>
                <dd className="mt-1">{selected.framework}</dd>
              </div>
              <div>
                <dt className="text-kicker tracking-wide text-muted uppercase">Owner</dt>
                <dd className="mt-1">{selected.owner}</dd>
              </div>
            </dl>
            {selected.live ? (
              <div className="border border-accent bg-accent-tint px-3 py-2">
                <p className="flex items-center gap-2 text-sm font-medium text-accent">
                  <span className="live-dot size-2 rounded-full bg-accent" aria-hidden />
                  Live · {selected.live.age}
                </p>
                <p className="mt-1 text-sm text-secondary">{selected.live.title}</p>
              </div>
            ) : (
              <div>
                <p className="text-kicker tracking-wide text-muted uppercase">Last completed</p>
                <p className="mt-1 text-sm">{selected.lastSummary}</p>
              </div>
            )}
            <div>
              <p className="text-kicker tracking-wide text-muted uppercase">Budget today</p>
              <p className="num mt-1 text-sm">
                {money(selected.budgetUsed)} of {money(selected.budgetCap)}
              </p>
              <div className="mt-2 h-1.5 bg-page">
                <div
                  className={cn(
                    "h-full",
                    selected.budgetUsed > selected.budgetCap
                      ? "bg-fail"
                      : selected.budgetUsed / selected.budgetCap > 0.9
                        ? "bg-warn"
                        : "bg-accent",
                  )}
                  style={{ width: `${Math.min(100, (selected.budgetUsed / selected.budgetCap) * 100)}%` }}
                />
              </div>
              {selected.budgetUsed > selected.budgetCap ? (
                <p className="mt-1 text-xs text-fail">Over the daily cap.</p>
              ) : null}
            </div>
            <div>
              <p className="text-kicker tracking-wide text-muted uppercase">Linked rules</p>
              <ul className="mt-2 space-y-1">
                {selected.rules.map((rule) => (
                  <li key={rule}>
                    <Link to="/knowledge" search={{ doc: rule }} className="num text-sm text-accent">
                      {rule}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}

function DepButton({ node, on, onSelect }: { node: DepNode; on: boolean; onSelect: () => void }) {
  const hot = node.errorRate > 0.05;
  return (
    <button
      type="button"
      onClick={onSelect}
      className={cn(
        "w-36 border bg-surface px-2 py-2 text-left",
        on ? "border-accent" : "border-border",
        hot && "ring-2 ring-fail",
      )}
    >
      <span className="block text-kicker tracking-wide text-muted uppercase">{node.kind}</span>
      <span className="mt-1 block truncate text-sm font-medium">{node.name}</span>
      <span className="num mt-1 block text-kicker text-secondary">
        p95 {duration(node.p95ms)} · {pct(node.errorRate)} err
      </span>
    </button>
  );
}

function groupBy<T>(items: T[], key: (item: T) => string) {
  const map = new Map<string, T[]>();
  for (const item of items) {
    const id = key(item);
    const list = map.get(id);
    if (list) list.push(item);
    else map.set(id, [item]);
  }
  return map;
}
