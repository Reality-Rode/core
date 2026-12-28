import { ArrowRight, Gavel, UserRound, Users } from "@/components/icons";
import { typeClass } from "@/components/RecordType";
import { displayName, stepName, type MapProps, type TeamRole } from "@/lib/teamMap";
import { ChannelMap } from "./ChannelMap";
import { AttemptHistory, StepProgress } from "./ExecutionBar";
import type { Execution } from "@/lib/execution";

type Props = Omit<MapProps, "flow"> & {flow?: MapProps["flow"]};

function RoleCard({ role, name, active, onClick, progress }: {
  progress?: Execution["steps"][string];
  role: TeamRole; name: string; active: boolean; onClick: () => void;
}) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active}
      className={`h-full w-full min-w-0 rounded-lg border border-border border-l-4 border-l-[var(--rr-edge)] bg-page p-2.5 text-left hover:border-[var(--rr-state-active-ink)] focus-visible:ring-2 focus-visible:ring-[var(--rr-state-active-ink)] aria-pressed:border-[var(--rr-state-active-ink)] aria-pressed:bg-[var(--rr-state-active-tint)] sm:p-3 ${typeClass("role")}`}>
      <span className="flex items-center gap-1.5 text-sm font-semibold text-[var(--rr-ink)]"><UserRound size={14} />{name}</span>
      <StepProgress step={progress} />
      <span className="mt-1 hidden text-xs leading-5 text-secondary sm:line-clamp-2">{role.responsibility}</span>
      <span className="mt-2 flex items-center gap-1 text-xs text-muted">
        <Gavel size={13} className={typeClass("policy") + " text-[var(--rr-ink)]"} />{role.policies.length} {role.policies.length === 1 ? "policy" : "policies"}
      </span>
    </button>
  );
}

export function TeamChart(props: Props) {
  const { team, flow, selected, onSelect, onSwitch, stepId } = props;
  const byRole = new Map(team.roles.map(role => [role.id, role]));
  const active = byRole.get(selected);
  const steps = flow?.steps ?? [];
  const current = steps.find(s => s.id === stepId) ?? steps.find(s => s.role === selected);
  const supporting = team.roles.filter(role => !steps.some(step => step.role === role.id));

  function inspect(id: string, step?: string) {
    onSelect(id, step);
    if (window.matchMedia("(max-width: 1279px)").matches) {
      document.getElementById("role-inspector")?.focus();
    }
  }

  if (!team.roles.length) return <p className="text-sm text-muted">No roles are available for this team.</p>;

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(280px,340px)]">
      <section className="min-w-0 space-y-4" aria-label="Team connections">
        {flow?.communication && <ChannelMap {...props} flow={flow} onInspect={inspect} />}
        <div className="rounded-xl border border-border bg-surface p-3 sm:p-5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-semibold">{flow ? "Task handoffs" : "Team roles"}</h2>
            <span className={typeClass("role") + " flex items-center gap-1.5 text-xs text-[var(--rr-ink)]"}><Users size={15} />{team.roles.length} {team.roles.length === 1 ? "role" : "roles"}</span>
          </div>
          {flow && <>
            <p className="mb-4 text-xs leading-5 text-secondary">
              Arrows show who receives the work next.
              {flow.communication == null && " This workflow does not specify who can message whom."}
            </p>
            {/* Each row reverses the previous one so the down arrow always meets the next card. */}
            <ol aria-label="Handoff order" className={typeClass("handoff")}>
              {steps.map((step, index) => {
                if (index % 2) return null;
                const second = steps[index + 1];
                const reverse = index % 4 === 2;
                const card = (item: typeof step) => {
                  const role = byRole.get(item.role);
                  return role && <RoleCard role={role} name={stepName(flow, item)} active={current === item}
                    progress={props.execution?.steps[item.id]}
                    onClick={() => inspect(role.id, item.id)} />;
                };
                return <li key={step.id}>
                  {index > 0 && <div aria-hidden className="grid h-7 grid-cols-[1fr_12%_1fr]">
                    <span className={"relative mx-auto w-0.5 bg-[var(--rr-edge)] " + (reverse ? "col-start-3" : "")}>
                      <span className="absolute bottom-0 left-1/2 -translate-x-1/2 border-x-[5px] border-t-[9px] border-x-transparent border-t-[var(--rr-edge)]" />
                    </span>
                  </div>}
                  <div className={"flex items-stretch " + (reverse ? "flex-row-reverse" : "")}>
                    <div className="w-[44%]">{card(step)}</div>
                    {second && <>
                      <span aria-hidden className={"relative h-0.5 w-[12%] self-center bg-[var(--rr-edge)] " + (reverse ? "rotate-180" : "")}>
                        <span className="absolute right-0 top-1/2 -translate-y-1/2 border-y-[5px] border-l-[9px] border-y-transparent border-l-[var(--rr-edge)]" />
                      </span>
                      <div className="w-[44%]">{card(second)}</div>
                    </>}
                  </div>
                </li>;
              })}
            </ol>
          </>}
          {supporting.length > 0 && <>
            {flow && <h3 className="mb-2 mt-5 border-t border-border pt-4 text-xs font-medium text-muted">Other roles outside this workflow</h3>}
            <div className="grid gap-2 sm:grid-cols-2">
              {supporting.map(role => <RoleCard key={role.id} role={role} name={displayName(role.id)}
                active={selected === role.id} onClick={() => inspect(role.id)} />)}
            </div>
          </>}
        </div>
      </section>
      <aside id="role-inspector" tabIndex={-1} aria-live="polite"
        className="min-w-0 scroll-mt-20 space-y-4 rounded-xl border border-border bg-surface p-4 text-sm">
        {active ? <>
          <header>
            <p className={typeClass("role") + " text-xs font-semibold uppercase tracking-wider text-[var(--rr-ink)]"}>Role details</p>
            <h2 className="mt-1 text-lg font-semibold">{displayName(active.id)}</h2>
            <p className="text-xs text-muted">{active.id}</p>
            {current && <StepProgress step={props.execution?.steps[current.id]} />}
          </header>
          {current && <AttemptHistory step={props.execution?.steps[current.id]} />}
          <p className="leading-6 text-secondary">{active.responsibility || "No responsibility summary provided."}</p>
          {current && <button type="button" onClick={() => onSwitch(active.id, current.id)}
            className="flex items-center gap-2 font-semibold text-[var(--rr-state-active-ink)] hover:underline">
            View handoff <ArrowRight size={15} />
          </button>}
          <section>
            <h3 className="font-semibold">Expected output</h3>
            <p className="mt-1 text-secondary">{active.output || "No output specified."}</p>
          </section>
          <section>
            <h3 className="mb-2 font-semibold">Role policies</h3>
            {active.policies.map(id => {
              const shared = team.roles.filter(role => role.id !== active.id && role.policies.includes(id));
              return <details key={id} className="mb-1 rounded-lg border border-border px-3 py-2 text-xs">
                <summary className={typeClass("policy") + " cursor-pointer font-medium text-[var(--rr-ink)]"}><Gavel size={13} className="mr-1 inline" />{displayName(id)}{shared.length > 0 && " · shared"}</summary>
                <p className="mt-2 leading-5">{team.policies.find(policy => policy.id === id)?.summary || "No summary available."}</p>
                {!!shared.length && <p className="mt-2 text-muted">Also required by {shared.map(role => displayName(role.id)).join(", ")}</p>}
              </details>;
            })}
            {!active.policies.length && <p className="text-secondary">No role policies listed.</p>}
          </section>
          <section>
            <h3 className="font-semibold">Forbidden actions</h3>
            <p className="mt-1 text-secondary">{active.forbidden.join(" · ") || "None listed."}</p>
          </section>
        </> : <p>Select a role to inspect its responsibilities.</p>}
      </aside>
    </div>
  );
}
