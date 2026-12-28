import { useSearchParams } from "react-router-dom";
import { History, Network, Workflow } from "lucide-react";
import { TeamChart } from "./TeamChart";
import { DeliveryMap } from "./DeliveryMap";
import type { TeamMap } from "@/lib/teamMap";

const sources = [
  ["current", "Current organization"],
  ["base-software-dev", "Engineering · example"],
  ["game-dev-studio", "Game Dev Studio · example"],
] as const;

const views = [
  ["team", "Organization", Network],
  ["flow", "Workflow map", Workflow],
  ["runs", "Run history", History],
] as const;

export function explorerView(query: URLSearchParams) {
  if (query.has("run") || query.has("session") || query.get("view") === "runs") return "runs";
  return query.get("view") === "flow" ? "flow" : "team";
}

export function TeamExplorer({ maps }: { maps?: Record<string, TeamMap> }) {
  const [query, setQuery] = useSearchParams();
  const view = explorerView(query);
  const available = sources.filter(([id]) => maps?.[id]);
  const source = available.find(([id]) => id === query.get("team"))?.[0] ?? "current";
  const team = maps?.[source];
  const flow = team?.workflows.find(item => item.id === query.get("flow")) ?? team?.workflows[0];
  const selected = team?.roles.find(item => item.id === query.get("role"))?.id
    ?? flow?.steps[0]?.role ?? team?.roles[0]?.id ?? "";

  function change(patch: Record<string, string>, replace = false) {
    const next = new URLSearchParams(query);
    for (const key of ["session", "run"]) next.delete(key);
    for (const [key, value] of Object.entries(patch)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setQuery(next, { replace });
  }

  const props = team && {
    team, flow, selected,
    onSelect: (role: string) => change({ role }, true),
    onSwitch: (role = selected) => change({ role, view: view === "team" ? "flow" : "team" }),
  };
  const selector = "mt-1 block w-full rounded-control border border-border bg-surface px-3 py-2 text-sm font-medium text-fg";
  return (
    <section className="mb-5 min-w-0 space-y-4">
      <nav aria-label="Workflow views" className="flex flex-wrap gap-1 border-b border-border">
        {views.map(([id, label, Icon]) => (
          <button type="button" key={id} aria-current={id === view ? "page" : undefined}
            className={"flex items-center gap-1 border-b-2 px-1 py-3 text-xs sm:gap-2 sm:px-3 sm:text-sm font-medium " +
              (id === view ? "border-accent text-accent-mid" : "border-transparent text-muted hover:text-fg")}
            onClick={() => change({ view: id })}>
            <Icon size={16} aria-hidden />{label}
          </button>
        ))}
      </nav>
      {view !== "runs" && <>
        <div className="flex flex-wrap items-end gap-3 text-xs text-secondary">
          <label className="min-w-0 max-w-full grow sm:grow-0">Team
            <select className={selector} value={source} onChange={e => change({team: e.target.value, flow: "", role: ""})}>
              {available.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          {team && team.workflows.length > 0 && <label className="min-w-0 max-w-full grow sm:grow-0">Workflow definition
            <select className={selector} value={flow?.id} onChange={e => change({flow: e.target.value, role: ""})}>
              {team.workflows.map(item => <option key={item.id} value={item.id}>{item.id}</option>)}
            </select>
          </label>}
          {source !== "current" && <span className="pb-2 text-accent-mid">Starter template · read only</span>}
        </div>
        {props ? <div key={source + "/" + (flow?.id ?? "")} className="min-w-0 [overflow-wrap:anywhere]">
          {view === "team" ? <TeamChart {...props} /> : flow ? (
            <DeliveryMap {...props} flow={flow} />
          ) : <p className="text-sm text-muted">No workflow definition is available for this team.</p>}
        </div> : <p className="text-sm text-muted">Organization map unavailable.</p>}
      </>}
    </section>
  );
}
