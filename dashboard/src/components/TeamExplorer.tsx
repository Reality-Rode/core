import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Activity, ArrowRight, Building2, CodeXml, Gamepad2, GitBranch, ListTree, Users } from "@/components/icons";
import { typeClass } from "./RecordType";
import { TeamChart } from "./TeamChart";
import { DeliveryMap } from "./DeliveryMap";
import { ChannelMap } from "./ChannelMap";
import { ExecutionBar } from "./ExecutionBar";
import { GuidedUpgrade } from "./GuidedUpgrade";
import { ProjectWizard } from "./ProjectWizard";
import { TeamSetup } from "./TeamSetup";
import { TeamDirectories } from "./TeamDirectories";
import { executions, selectedExecution, type ManagedRun } from "@/lib/execution";
import { isAuthoringAvailable, type WorkflowSession } from "@/lib/api";
import { deliveryMap, displayName, guidedWorkflowPair, rolePolicies, type TeamGroup, type TeamMap } from "@/lib/teamMap";
import { useTeamScope } from "@/lib/teamScope";
import { starters, teamWorkflowOptions } from "@/lib/teamSetup";
import { explorerView } from "@/lib/studioCatalog";
export { explorerView };

const actionBase = "rr-focus inline-flex min-h-10 items-center justify-center gap-1.5 rounded-control border px-3 py-2 text-sm font-semibold";
const action = actionBase + " border-border bg-surface text-fg hover:bg-page";
// Kept apart from action: two background classes on one element are decided by stylesheet order, not class order.
const primaryAction = actionBase + " border-accent bg-accent text-white hover:opacity-90";
const guide = [["policies", "Create a policy"], ["roles", "Create a role"], ["workflows", "Create a workflow"]] as const;
const views = [
  ["team", "Team", Users, "role"],
  ["flow", "Workflow map", GitBranch, "workflow"],
  ["runs", "Run history", Activity, "run"],
] as const;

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
  const [status, setStatus] = useState("");
  const scope = useTeamScope();
  const organizationId = scope.organizationId;
  const isDefault = organizationId === "default";
  const authoring = isAuthoringAvailable();
  const available = isDefault ? starters.filter(item => maps[item.id]) : [];
  // Keep links from the first preview working. New links separate examples and local teams.
  const starter = available.find(item => item.id === (query.get("example") ?? query.get("team")));
  const example = starter?.id;
  const group = !example && groups.find(item => item.id === query.get("group"));
  const preferred = scope.snapshot.payload?.default_workflow;
  const current = maps.current && deliveryMap(maps.current, preferred);
  const source = scope.scopeQuery ? scope.map : maps.current;
  const guidedTeam = group || (!query.has("group") ? groups.find(item => item.id === organizationId) : undefined);
  const pair = !isDefault && !example && guidedTeam?.id === organizationId ? guidedWorkflowPair(source, preferred) : undefined;
  const guided = pair && guidedTeam?.workflow_ids.includes(pair.session.id) &&
    guidedTeam.workflow_ids.includes(pair.managed.id) ? pair : undefined;
  const view = explorerView(query, Boolean(guided));
  const requestedFlow = query.get("flow");
  const requestedExecution = query.get("execution");
  const recordedFlow = !requestedFlow && requestedExecution && requestedExecution !== "definition" && !example
    ? source?.workflows.find(item => executions(item, sessions, runs).some(entry => entry.key === requestedExecution))?.id
    : undefined;
  const liveFlow = !requestedFlow && requestedExecution === null && view !== "runs" && !example
    ? selectedExecution(source?.workflows.flatMap(item => executions(item, [], runs)) ?? [], null)?.run?.workflow_id : undefined;
  const team = source && deliveryMap(source, requestedFlow ?? recordedFlow ?? liveFlow ?? guided?.managed.id ?? preferred);
  const emptyTeam = Boolean(group && team && team.workflows.length === 0 && team.roles.length === 0);
  // Feature the collaborative example in the preview only. Installed teams keep their own workflow.
  const preview = example ? team?.workflows.find(item => item.preview_only)?.id : undefined;
  const flow = requestedFlow !== null
    ? team?.workflows.find(item => item.id === requestedFlow)
    : team?.workflows.find(item => item.id === (recordedFlow ?? preview ?? liveFlow ?? guided?.managed.id)) ?? team?.workflows[0];
  const availableRuns = view !== "runs" && !example && flow ? executions(flow, sessions, runs) : [];
  const execution = selectedExecution(availableRuns, requestedExecution);
  const executionKey = requestedExecution === "definition" ? "" : requestedExecution ?? execution?.key ?? "";
  const selectedFlowId = flow?.id;
  useEffect(() => {
    if (requestedExecution !== null || !executionKey || !selectedFlowId) return;
    const next = new URLSearchParams(query);
    next.set("execution", executionKey);
    next.set("flow", selectedFlowId);
    setQuery(next, { replace: true });
  }, [query, setQuery, executionKey, requestedExecution, selectedFlowId]);
  const pinned = query.has("step") || query.has("role");
  const step = flow?.steps.find(item => item.id === (pinned ? query.get("step") : execution?.current));
  const selected = step?.role ?? team?.roles.find(item => item.id === query.get("role"))?.id
    ?? flow?.steps[0]?.role ?? team?.roles[0]?.id ?? "";
  const guidedManaged = guided && flow?.id === guided.managed.id;
  const guidedSession = guided && flow?.id === guided.session.id;
  const messages = query.get("map") === "messages" || (!query.has("map") && (flow?.preview_only === true || guidedManaged === true));
  const alternative = guided?.managed ?? team?.workflows.find(item => item.communication?.length);
  const setup = query.get("setup");
  const setupMode = authoring && ((setup === "team" && !example) || (setup === "organization" && isDefault)) ? setup : undefined;
  const directorySetup = query.get("configure") === "team-directories";
  const directorySettings = group ? `/settings?${new URLSearchParams({ group: group.id })}` : "/settings";

  const originalFlow = source?.workflows.find(flow => flow.id === preferred &&
    flow.source === "guided-setup" && !flow.preview_only && flow.communication == null);
  const upgradeTeam = authoring && !isDefault && !example && view !== "runs" && !guided && originalFlow?.id.startsWith("workflow-") &&
    guidedTeam?.id === organizationId && guidedTeam.workflow_ids.includes(originalFlow.id) ? guidedTeam : undefined;
  const onUpgradeApplied = useCallback(() => {
    setStatus("Managed workflow is available for this team.");
    refresh();
  }, [refresh]);

  function changedQuery(patch: Record<string, string>) {
    const next = new URLSearchParams(query);
    for (const key of ["session", "run", "team", "configure"]) next.delete(key);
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
    return next;
  }

  function change(patch: Record<string, string>, replace = false) {
    setQuery(changedQuery(patch), { replace });
  }

  function teamQuery(groupId: string, exampleId: string) {
    return changedQuery({ group: groupId, example: exampleId, flow: "", role: "", step: "", map: "", setup: "" });
  }

  function switchTeam(groupId: string, exampleId: string) {
    setQuery(teamQuery(groupId, exampleId));
  }

  function toggleSetup(mode: "" | "team" | "organization" | "project") {
    const next = new URLSearchParams(query);
    if (mode) next.set("setup", mode);
    else next.delete("setup");
    setQuery(next, { replace: true });
  }

  function onTeamCreated(created: TeamGroup) {
    scope.addTeam(created);
    setStatus(`${created.name} created.`);
    const next = teamQuery(created.id, "");
    next.delete("view");
    setQuery(next, { replace: true });
    refresh();
  }

  const hasBlankSetup = authoring && !isDefault && !group && !example && !teamWorkflowOptions(maps.current).length;
  const workflowEdit = new URLSearchParams({ tab: "workflows", edit: flow?.id ?? "" });
  if (group) workflowEdit.set("group", group.id);
  const props = team && {
    team: flow ? {...team, roles: team.roles.map(role => ({...role, policies: rolePolicies(role, [flow])}))} : team,
    selected, stepId: step?.id, execution, following: !!execution && !pinned,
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
      {setup === "project" && authoring && isDefault &&
        <ProjectWizard onClose={() => toggleSetup("")} onManual={() => toggleSetup("organization")} />}
      {setupMode && <TeamSetup key={setupMode} mode={setupMode} organization={scope.organizationName}
        map={current} initialStarter={example} onClose={() => toggleSetup("")} onTeamCreated={onTeamCreated} />}
      {(setup === "team" || setup === "organization" || (setup === "project" && (!authoring || !isDefault))) && !setupMode &&
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface p-3 text-sm text-secondary">
          <span>{!authoring ? "Setup is available on the local desktop dashboard." : example && setup === "team"
            ? "Return to the organization to create a team." : "Create a new organization from Default."}</span>
          {!isDefault && authoring && (setup === "organization" || setup === "project")
            ? <a className={action} href={"/o/default/workflow?setup=" + setup}>Open setup in Default <ArrowRight /></a>
            : <button className={action} type="button" onClick={() => toggleSetup("")}>Dismiss</button>}
        </div>}
      {setup === "ready" && authoring && !isDefault && <section role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-4">
        <div><h2 className="font-semibold">Project setup complete</h2>
          <p className="mt-1 text-sm text-secondary">New chats in your project folder use the session workflow automatically.{guided && " The managed workflow has separate message permissions for managed runs."}</p>
        </div>
        <button className={action} onClick={() => toggleSetup("")}>Dismiss</button>
      </section>}
      {status && <p role="status" className="text-sm font-medium text-pass">{status}</p>}
      {upgradeTeam && <GuidedUpgrade key={organizationId + "/" + upgradeTeam.id} organization={organizationId} teamId={upgradeTeam.id} onApplied={onUpgradeApplied} />}
      {view !== "runs" && <>
        {starter ? <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-3 sm:p-4" aria-label="Starter preview">
          <div className="min-w-0">
            <p className="text-xs font-medium text-secondary">Starter template · Read-only preview</p>
            <h2 className="mt-1 text-base font-semibold text-fg">{starter.name}</h2>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={action} onClick={() => switchTeam("", "")}>Back to organization</button>
            {authoring && <button type="button" className={action + " border-accent text-accent-mid"} aria-haspopup="dialog"
              onClick={() => toggleSetup("organization")}>Use this starter <ArrowRight /></button>}
          </div>
        </section> : view === "team" && <>
          <section aria-label="Active organization and team"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-3 sm:p-4">
            <div className="flex min-w-0 flex-wrap items-center gap-x-5 gap-y-2">
              <div className="min-w-0">
                <p className="text-xs font-medium text-secondary">Organization</p>
                <p className="mt-1 flex items-center gap-1.5 font-semibold text-fg">
                  <Building2 className="shrink-0 text-accent-mid" /><span className="min-w-0 break-words">{scope.organizationName}</span>
                </p>
              </div>
              <div className="min-w-0 border-l border-border pl-5">
                <p className="text-xs font-medium text-secondary">Team view</p>
                <p className="mt-1 flex items-center gap-1.5 font-semibold text-fg">
                  <Users className="shrink-0 text-accent-mid" /><span className="min-w-0 break-words">{group ? group.name : "All teams"}</span>
                </p>
              </div>
            </div>
            {authoring && <div className="flex flex-wrap gap-2">
              {isDefault ? <button type="button" className={primaryAction} aria-haspopup="dialog"
                onClick={() => toggleSetup("project")}>New project with AI <ArrowRight /></button>
                : <a className={primaryAction} href="/o/default/workflow?setup=project">New project with AI <ArrowRight /></a>}
              <button type="button" className={action} aria-haspopup="dialog"
                onClick={() => toggleSetup("team")}><Users />New team</button>
              {isDefault ? <button type="button" className={action} aria-haspopup="dialog"
                onClick={() => toggleSetup("organization")}><Building2 />New organization</button>
                : <a className={action} href="/o/default/workflow?setup=organization"><Building2 />New organization</a>}
            </div>}
          </section>
          {authoring && directorySetup && <TeamDirectories />}
          {authoring && !directorySetup && (group || groups.length > 0 || !isDefault) && <section aria-label="Team directories"
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface p-3 sm:p-4">
            <div className="flex min-w-0 items-center gap-3">
              <span className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-tint text-accent-mid"><ListTree size={19} /></span>
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-fg">{isDefault ? "Team directories" : "Project setup"}</h2>
                <p className="mt-1 text-xs leading-5 text-secondary">{isDefault
                  ? <>Link local folders to {group ? group.name : "a team"} for automatic role selection in new chats.</>
                  : "Assign local folders to teams and review optional project instructions."}</p>
              </div>
            </div>
            <Link className={action} to={directorySettings}>{isDefault ? "Manage directories" : "Open project setup"} <ArrowRight /></Link>
          </section>}
          {available.length > 0 && <section aria-labelledby="starter-templates-title">
            <h2 id="starter-templates-title" className="mb-2 text-sm font-semibold text-fg">Starter templates</h2>
            <div className="grid gap-2 sm:grid-cols-2">
              {available.map(item => {
                const Icon = item.id === "game-dev-studio" ? Gamepad2 : CodeXml;
                const count = maps[item.id].roles.length;
                return <Link key={item.id} to={{ search: teamQuery("", item.id).toString() }}
                  className="rr-focus flex min-w-0 items-center gap-3 rounded-xl border border-border bg-surface p-3 hover:border-accent sm:p-4">
                  <span className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-tint text-accent-mid"><Icon size={19} /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-semibold text-fg">{item.name}</span>
                    <span className="mt-1 block text-xs text-secondary">Read-only preview · {count} {count === 1 ? "role" : "roles"}</span>
                  </span>
                  <ArrowRight size={17} className="shrink-0 text-accent-mid" />
                </Link>;
              })}
            </div>
          </section>}
          {hasBlankSetup && <section className="rounded-xl border border-border bg-surface p-3 sm:p-4" aria-label="Set up this organization">
            <h2 className="text-sm font-semibold text-fg">Set up this organization</h2>
            <p className="mt-1 text-sm text-secondary">Create a policy, give it to a role and use that role in a workflow.</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {guide.map(([tab, label]) => <Link key={tab} className={action} to={`/studio?tab=${tab}`}>{label}<ArrowRight /></Link>)}
            </div>
          </section>}
        </>}
        <div className="flex flex-wrap items-end gap-3 text-xs text-secondary">
          {team && team.workflows.length > 0 && <label className="min-w-0 max-w-full">Workflow definition
            <select className={selector} value={flow?.id ?? requestedFlow ?? ""} onChange={e => change({flow: e.target.value, role: "", step: "", map: ""})}>
              {requestedFlow && !flow && <option disabled value={requestedFlow}>Workflow unavailable</option>}
              {team.workflows.map(item => <option key={item.id} value={item.id}>{displayName(item.id)}</option>)}
            </select>
          </label>}
          {!example && flow && !flow.preview_only && flow.communication != null && authoring &&
            <Link className="rr-focus inline-flex items-center gap-1.5 py-2 font-semibold text-accent-mid hover:underline"
              to={"/studio?" + workflowEdit.toString()}>
              <GitBranch size={15} />Edit workflow
            </Link>}
        </div>
        {emptyTeam && group ? <section aria-label="Empty team" className="rounded-xl border border-border bg-surface p-4 sm:p-5">
          <h2 className="text-base font-semibold text-fg">This team has no workflows yet</h2>
          {authoring && scope.snapshot.catalog?.workflow.workflow_assignment_team_ids?.includes(group.id) && <>
            <p className="mt-1 max-w-2xl text-sm leading-6 text-secondary">Create roles and workflows in Studio, then choose this team when you promote a workflow.</p>
            <div className="mt-3 flex flex-wrap gap-2">
            {guide.map(([tab, label]) => <Link key={tab} className={action} to={`/studio?tab=${tab}`}>{label}<ArrowRight /></Link>)}
            </div>
          </>}
        </section> : props && (!hasBlankSetup || props.team.roles.length > 0) ? <div key={(example || "current") + "/" + (group ? group.id : "") + "/" + flow?.id}
          className="min-w-0 [overflow-wrap:anywhere]">
          {!example && flow && !flow.preview_only && !scope.snapshot.teamOnly && <ExecutionBar
            options={availableRuns} execution={execution} requested={executionKey}
            flow={flow} pinned={pinned} generatedAt={generatedAt} refreshing={refreshing} refresh={refresh}
            onChange={key => change({execution: key || "definition", flow: flow.id, group: group ? group.id : "", step: "", role: ""})}
            follow={() => change({step: "", role: ""}, true)}
            history={() => change({view: "runs"})} />}
          {flow?.preview_only && <p className="mb-3 text-xs text-secondary">Example only · This workflow is excluded from studio installations.</p>}
          {guidedSession && <p className="mb-3 text-xs text-secondary">Session workflow · New chats in the project folder use this workflow automatically.</p>}
          {guidedManaged && <p className="mb-3 text-xs text-secondary">Managed workflow · These permissions govern messages in managed runs. Automatic project chats use the session workflow.</p>}
          {flow && flow.communication == null && alternative && (view === "team" || messages || guidedSession) &&
            <div className="mb-3">
              <button type="button" className="text-xs font-medium text-accent-mid hover:underline"
                onClick={() => change({flow: alternative.id, role: "", step: "", view: "flow", map: "messages"})}>
                See message permissions in {guided ? "the managed workflow" : displayName(alternative.id)} →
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
        </div> : !hasBlankSetup && <p className="text-sm text-muted">Team map unavailable.</p>}
      </>}
    </section>
  );
}
