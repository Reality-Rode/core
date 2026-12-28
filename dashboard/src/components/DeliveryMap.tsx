import { ArrowDown, ArrowRight, ArrowUpLeft, CheckCircle2, ClipboardList, CornerDownLeft, Gavel, GitBranch } from "@/components/icons";
import { displayName, type MapProps, type TeamStep } from "@/lib/teamMap";
import { typeClass } from "@/components/RecordType";
import { AttemptHistory, StepProgress } from "./ExecutionBar";

const frame = `rounded-control border border-border border-l-4 border-l-[var(--rr-edge)] bg-surface ${typeClass("workflow")}`;


function StepDetails({ step, index, roleName, rolePolicies, roleForbidden, policySummaries }: {
  step: TeamStep;
  index: number;
  roleName: string;
  rolePolicies: string[];
  roleForbidden: string[];
  policySummaries: Map<string, string>;
}) {
  return <div className="grid gap-3 border-t border-border p-3 xl:grid-cols-2" id={`delivery-details-${index}`}>
    <section className="space-y-2">
      <h4 className="text-xs font-semibold text-fg">Required checks</h4>
      {step.checks.length ? <ul className="space-y-1 text-xs text-secondary">{step.checks.map((check, i) => <li key={`${check}-${i}`} className={`${typeClass("check")} flex gap-2`}><ClipboardList size={14} className="mt-0.5 shrink-0 text-[var(--rr-ink)]" />{check}</li>)}</ul> : <p className="text-xs text-muted">No checks declared.</p>}
      <h4 className="pt-1 text-xs font-semibold text-fg">Policies</h4>
      {step.policies.length || rolePolicies.length ? (
        <ul className="space-y-1 text-xs text-secondary">
          {[...new Set([...rolePolicies, ...step.policies])].map(id => (
            <li key={id}>
              <details>
                <summary className={typeClass("policy") + " cursor-pointer text-[var(--rr-ink)]"}><Gavel size={13} className="mr-1 inline" />{displayName(id)}</summary>
                <p className="py-1 leading-5">{policySummaries.get(id) || "Summary unavailable."}</p>
              </details>
            </li>
          ))}
        </ul>
      ) : <p className="text-xs text-muted">No policies declared.</p>}
      {roleForbidden.length > 0 && <p className="text-xs text-secondary"><span className="font-medium text-fg">Forbidden</span> · {roleForbidden.join(" · ")}</p>}
    </section>
    <section className="space-y-2">
      <h4 className="text-xs font-semibold text-fg">Handoff output</h4>
      <p className="whitespace-pre-wrap break-words text-xs leading-relaxed text-secondary">{step.output || "No output contract declared."}</p>
      <div className="flex flex-wrap items-center gap-2 pt-1 text-xs text-muted">
        <span className="rounded-full border border-border bg-surface px-2 py-1">{step.attempts == null ? "Attempts not specified" : `${step.attempts} ${step.attempts === 1 ? "attempt" : "attempts"}`}</span>
      </div>
      {!roleName && <p className="text-xs text-warn">Role record is missing from this team map.</p>}
    </section>
  </div>;
}

export function DeliveryMap({ team, flow, selected, stepId, onSelect, onSwitch, execution }: MapProps) {
  const rolesById = new Map(team.roles.map((role) => [role.id, role]));
  const policySummaries = new Map(team.policies.map((policy) => [policy.id, policy.summary]));
  const safeActive = Math.max(0, flow.steps.findIndex(step => stepId ? step.id === stepId : step.role === selected));
  const current = flow.steps[safeActive];
  const role = rolesById.get(current?.role);
  const guidance = flow.guidance?.trim();

  return <div className="space-y-4 text-sm">
    <section className={`${frame} overflow-hidden`} aria-label={`Workflow ${flow.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-page px-4 py-3">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-[var(--rr-ink)]">Delivery route</p>
          <h3 className="mt-0.5 break-words text-sm font-semibold text-fg">{displayName(flow.id)}</h3>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--rr-edge)] bg-[var(--rr-tint)] px-2.5 py-1 text-xs font-medium text-[var(--rr-ink)]"><GitBranch size={14} />{flow.steps.length} {flow.steps.length === 1 ? "step" : "steps"}</span>
      </div>
      {flow.monitor && <p className="px-4 pt-3 text-xs text-secondary">Monitor · {flow.monitor}</p>}
      {guidance && <details className="border-b border-border bg-accent-tint/40 px-4 py-3">
        <summary className="cursor-pointer text-xs font-semibold text-[var(--rr-state-active-ink)]">Workflow guidance and human decisions</summary>
        <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-secondary">{guidance}</p>
      </details>}

      <div className="grid items-start gap-4 p-3 sm:p-4 lg:grid-cols-2">
        <ol aria-label="Ordered workflow steps">
          {flow.steps.map((step, index) => {
            const active = index === safeActive;
            const target = flow.returns.find(route => route.from === step.id)?.to;
            return (
              <li key={step.id}>
                {index > 0 && <ArrowDown className="ml-6 text-[var(--rr-ink)]" size={18} aria-hidden />}
                <button type="button" aria-pressed={active} aria-controls="step-inspector"
                  onClick={() => {
                    onSelect(step.role, step.id);
                    if (window.matchMedia("(max-width: 1023px)").matches) {
                      document.getElementById("step-inspector")?.focus();
                    }
                  }}
                  className={typeClass("handoff") + " flex w-full items-center gap-3 rounded-lg border border-l-4 border-l-[var(--rr-edge)] p-3 text-left " +
                    (active ? "border-[var(--rr-state-active-ink)] bg-[var(--rr-state-active-tint)]" : "border-border hover:border-[var(--rr-state-active-ink)]")}>
                  <span className={"grid size-8 shrink-0 place-items-center rounded-full font-mono text-xs " +
                    (active ? "bg-[var(--rr-state-active-ink)] text-white" : "bg-page text-secondary")}>
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span className="min-w-0 grow">
                    <span className="block font-semibold">{displayName(step.id)}</span>
                    {displayName(step.role) !== displayName(step.id) && <span className="text-xs text-secondary">{displayName(step.role)}</span>}
                    <StepProgress step={execution?.steps[step.id]} />
                    {target && <span className="mt-1 flex items-center gap-1 text-xs text-[var(--rr-ink)]">
                      <ArrowUpLeft size={14} /> Rework to {displayName(target)}
                    </span>}
                  </span>
                  {step.checks.length > 0 && <ClipboardList className={typeClass("check") + " shrink-0 text-[var(--rr-ink)]"} aria-hidden={false} aria-label="Required checks" />}
                  <ArrowRight size={15} aria-hidden className="shrink-0 text-muted" />
                </button>
              </li>
            );
          })}
        </ol>
        {current && <aside id="step-inspector" tabIndex={-1} aria-live="polite"
          className="min-w-0 scroll-mt-24 rounded-lg border border-border bg-page">
          <div className="space-y-2 p-4">
            <h3 className="font-semibold">{displayName(current.role)}</h3>
            <StepProgress step={execution?.steps[current.id]} />
            <AttemptHistory step={execution?.steps[current.id]} />
            <p className="text-xs leading-relaxed text-secondary">{role?.responsibility}</p>
            <button type="button" className="text-xs font-semibold text-[var(--rr-state-active-ink)] underline"
              disabled={!role} onClick={() => onSwitch(current.role, current.id)}>Inspect selected role</button>
          </div>
          <StepDetails key={current.id} step={current} index={safeActive} roleName={role?.id ?? ""}
            rolePolicies={role?.policies ?? []} roleForbidden={role?.forbidden ?? []} policySummaries={policySummaries} />
          <p className="border-t border-border p-3 text-xs font-medium">
            {flow.steps[safeActive + 1] ? "Next handoff · " + displayName(flow.steps[safeActive + 1].role) : flow.completion}
          </p>
        </aside>}
      </div>

      <div className="grid gap-2 border-t border-border bg-page p-3 sm:grid-cols-2 sm:p-4">
        <div className="rounded-control border border-border bg-surface p-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-fg"><CornerDownLeft size={15} className="text-[var(--rr-ink)]" />Recovery</div>
          <p className="mt-1.5 whitespace-pre-wrap break-words text-xs leading-relaxed text-secondary">{flow.recovery || "No recovery guidance provided."}</p>
        </div>
        <div className="rounded-control border border-pass/25 bg-pass-tint/40 p-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-fg"><CheckCircle2 size={15} className="text-pass" />Completion</div>
          <p className="mt-1.5 whitespace-pre-wrap break-words text-xs leading-relaxed text-secondary">{flow.completion || "No completion criteria provided."}</p>
        </div>
      </div>
    </section>

  </div>;
}
