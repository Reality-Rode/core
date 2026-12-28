import { Link, useSearchParams } from "react-router-dom";
import { Activity, BookOpen, GitBranch, Users } from "@/components/icons";
import { typeClass } from "./RecordType";
import { TeamChart } from "./TeamChart";
import { DeliveryMap } from "./DeliveryMap";
import { ChannelMap } from "./ChannelMap";
import { ExecutionBar } from "./ExecutionBar";
import { executions, type ManagedRun } from "@/lib/execution";
import { isAuthoringAvailable, type WorkflowSession } from "@/lib/api";
import { displayName, groupMap, type TeamGroup, type TeamMap } from "@/lib/teamMap";

const examples = [["base-software-dev", "Engineering"], ["game-dev-studio", "Game Dev Studio"]] as const;
const views = [
  ["team", "Team", Users, "role"],
  ["flow", "Workflow map", GitBranch, "workflow"],
  ["runs", "Run history", Activity, "run"],
] as const;

export function explorerView(query: URLSearchParams) {
  if (query.has("run") || query.has("session") || query.get("view") === "runs") return "runs";
  return query.get("view") === "flow" ? "flow" : "team";
}

type Props = {
  maps: Record<string, TeamMap>;
  groups?: TeamGroup[];
  sessions: WorkflowSession[];
  runs: ManagedRun[];
  generatedAt?: string;
  refreshing: boolean;
  refresh: () => void;
};

export function TeamExplorer({ maps, groups = [], sessions, runs, generatedAt, refreshing, refresh }: Props) {
  const [query, setQuery] = useSearchParams();
  const view = explorerView(query);
  const available = examples.filter(([id]) => maps[id]);
  // Keep links from the first preview working. New links separate examples and local teams.
  const example = available.find(([id]) => id === (query.get("example") ?? query.get("team")))?.[0];
  const group = !example && groups.find(item => item.id === query.get("group"));
  const team = example ? maps[example] : group && maps.current ? groupMap(maps.current, group) : maps.current;
  // Feature the collaborative example in the preview only. Installed teams keep their own workflow.
  const preview = example ? team?.workflows.find(item => item.preview_only)?.id : undefined;
  const flow = team?.workflows.find(item => item.id === (query.get("flow") ?? preview)) ?? team?.workflows[0];
  const executionKey = query.get("execution") ?? "";
  const availableRuns = view !== "runs" && !example && flow ? executions(flow, sessions, runs) : [];
  const execution = (!query.has("group") || group) && (!query.has("flow") || query.get("flow") === flow?.id)
    ? availableRuns.find(item => item.key === executionKey) : undefined;
  const pinned = query.has("step") || query.has("role");
  const step = flow?.steps.find(item => item.id === (pinned ? query.get("step") : execution?.current));
  const selected = step?.role ?? team?.roles.find(item => item.id === query.get("role"))?.id
    ?? flow?.steps[0]?.role ?? team?.roles[0]?.id ?? "";
  const messages = query.get("map") === "messages" || (!query.has("map") && flow?.preview_only === true);
  const alternative = team?.workflows.find(item => item.communication?.length);

  function change(patch: Record<string, string>, replace = false) {
    const next = new URLSearchParams(query);
    for (const key of ["session", "run", "team"]) next.delete(key);
    if ("group" in patch || "flow" in patch || "example" in patch) next.delete("execution");
    if (patch.view === "runs" && execution) {
      if (execution.run) next.set("run", execution.id);
      if (execution.session) next.set("session", execution.id);
    }
    if (patch.view === "runs") next.delete("execution");
    if (example) next.set("example", example);
    for (const [key, value] of Object.entries(patch)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setQuery(next, { replace });
  }

  function switchTeam(groupId: string, exampleId: string) {
    change({group: groupId, example: exampleId, flow: "", role: "", step: "", map: ""});
  }
  const props = team && {
    team, selected, stepId: step?.id, execution, following: !!execution && !pinned,
    onSelect: (role: string, step = "") => change({role, step}, true),
    onSwitch: (role = selected, step = "") => change({role, step, map: "handoffs", view: view === "team" ? "flow" : "team"}),
  };
  const selector = "mt-1 block w-full rounded-control border border-border bg-surface px-3 py-2 text-sm font-medium text-fg";
  return (
    <section className="mb-5 min-w-0 space-y-4">
      <nav aria-label="Workflow views" className="flex flex-wrap gap-1 border-b border-border">
        {views.map(([id, label, Icon, kind]) => (
          <button type="button" key={id} aria-current={id === view ? "page" : undefined}
            className={"rr-focus flex items-center gap-1 border-b-2 px-1 py-3 text-xs sm:gap-2 sm:px-3 sm:text-sm font-medium " +
              (id === view ? "border-accent text-accent-mid" : "border-transparent text-muted hover:text-fg")}
            onClick={() => change({ view: id })}>
            <Icon className={typeClass(kind) + " text-[var(--rr-ink)]"} />{label}
          </button>
        ))}
      </nav>
      {view !== "runs" && <>
        <div className="flex flex-wrap items-end gap-3 text-xs text-secondary">
          {example ? <label className="min-w-0 max-w-full">Template preview · read only
            <select className={selector} value={example} onChange={e => switchTeam("", e.target.value)}>
              {available.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label> : groups.length > 0 && <label className="min-w-0 max-w-full">Team
            <select className={selector} value={group ? group.id : ""} onChange={e => switchTeam(e.target.value, "")}>
              <option value="">All roles</option>
              {groups.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </label>}
          {team && team.workflows.length > 0 && <label className="min-w-0 max-w-full">Workflow definition
            <select className={selector} value={flow?.id} onChange={e => change({flow: e.target.value, role: "", step: "", map: ""})}>
              {team.workflows.map(item => <option key={item.id} value={item.id}>{displayName(item.id)}</option>)}
            </select>
          </label>}
          {!example && flow && !flow.preview_only && flow.communication != null && isAuthoringAvailable() &&
            <Link className="rr-focus inline-flex items-center gap-1.5 py-2 font-semibold text-accent-mid hover:underline"
              to={"/studio?tab=workflows&edit=" + encodeURIComponent(flow.id)}>
              <GitBranch size={15} />Edit workflow
            </Link>}
          {available.length > 0 && <button type="button" className="ml-auto flex items-center gap-2 py-2 font-semibold text-accent-mid hover:underline"
            onClick={() => switchTeam("", example ? "" : available[0][0])}>
            <BookOpen size={15} aria-hidden />{example ? "Back to organization" : "Explore templates"}
          </button>}
        </div>
        {props ? <div key={(example || "current") + "/" + (group ? group.id : "") + "/" + flow?.id}
          className="min-w-0 [overflow-wrap:anywhere]">
          {!example && flow && !flow.preview_only && <ExecutionBar
            options={availableRuns} execution={execution} requested={executionKey}
            flow={flow} pinned={pinned} generatedAt={generatedAt} refreshing={refreshing} refresh={refresh}
            onChange={key => change({execution: key, flow: flow.id, group: group ? group.id : "", step: "", role: ""})}
            follow={() => change({step: "", role: ""}, true)}
            history={() => change({view: "runs"})} />}
          {flow?.preview_only && <p className="mb-3 text-xs text-secondary">Example only · This workflow is excluded from studio installations.</p>}
          {flow && flow.communication == null && alternative && (view === "team" || messages) &&
            <div className="mb-3">
              <button type="button" className="text-xs font-medium text-accent-mid hover:underline"
                onClick={() => change({flow: alternative.id, role: "", step: "", view: "flow", map: "messages"})}>
                See message permissions in {displayName(alternative.id)} →
              </button>
            </div>}
          {view === "team" ? <TeamChart {...props} flow={flow} /> : flow ? <>
            <div className="mb-3 inline-flex rounded-lg border border-border bg-surface p-1 text-xs font-medium">
              {["Handoffs", "Communication"].map((label, index) =>
                <button type="button" key={label} aria-pressed={messages === Boolean(index)}
                  onClick={() => change({map: index ? "messages" : "handoffs"})}
                  className="rounded-md px-3 py-2 aria-pressed:bg-accent-tint aria-pressed:text-accent-mid">
                  {label}
                </button>)}
            </div>
            {messages ? <ChannelMap {...props} flow={flow} /> : <DeliveryMap {...props} flow={flow} />}
          </> : <p className="text-sm text-muted">No workflow definition is available for this team.</p>}
        </div> : <p className="text-sm text-muted">Team map unavailable.</p>}
      </>}
    </section>
  );
}
