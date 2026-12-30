import { displayName } from "@/lib/teamMap";
import { useId, useState } from "react";
import { ArrowDown, ArrowUp, ChevronRight, LockKeyhole, Plus, Trash2, X } from "lucide-react";
import type { WorkflowDraft } from "@/lib/workflowDraft";

type Step = WorkflowDraft["steps"][number];

const gateChecks = new Map<string, string>([
  ["test", "trusted-test"],
  ["review", "trusted-review"],
  ["security-review", "trusted-security"],
]);

const fieldClass = "min-w-0 rounded-control border border-border bg-page px-2.5 py-1.5 text-xs disabled:opacity-65";
const buttonClass = "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-control border border-border bg-surface px-2 py-1.5 text-xs font-medium hover:bg-page disabled:opacity-40";

function ListField({ label, values, onChange, requiredValue, choices, placeholder }: {
  label: string;
  values: string[];
  onChange: (values: string[]) => void;
  requiredValue?: string;
  choices?: string[];
  placeholder?: string;
}) {
  const id = useId();
  const [pending, setPending] = useState("");
  const available = choices?.filter((choice) => !values.includes(choice));
  const value = pending.trim();
  const canAdd = Boolean(value) && !values.includes(value) && (!available || available.includes(value));
  const add = () => {
    if (!canAdd) return;
    onChange([...values, value]);
    setPending("");
  };

  return (
    <div className="min-w-0 space-y-1.5">
      <label className="block text-xs font-medium text-secondary" htmlFor={id}>{label}</label>
      {values.length > 0 && (
        <ul className="flex flex-wrap gap-1" aria-label={label}>
          {values.map((item, index) => (
            <li key={`${index}-${item}`} className="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-control border border-border bg-page px-1.5 py-0.5">
              <span className="min-w-0 break-all font-mono text-kicker">{item}</span>
              {item === requiredValue ? (
                <span title="Required for this gate" className="shrink-0 text-muted">
                  <LockKeyhole aria-hidden="true" size={11} />
                  <span className="sr-only">Required for this gate</span>
                </span>
              ) : (
                <button type="button" className="shrink-0 rounded-sm p-0.5 text-muted hover:bg-surface hover:text-fail disabled:opacity-40"
                  aria-label={`Remove ${item}`} onClick={() => onChange(values.filter((_, itemIndex) => itemIndex !== index))}>
                  <X size={12} aria-hidden="true" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="flex gap-1.5">
        {available ? (
          <select id={id} className={`${fieldClass} flex-1`} value={available.includes(pending) ? pending : ""}
            onChange={(event) => setPending(event.target.value)} disabled={!available.length}>
            <option value="">{available.length ? "Choose a policy" : "No more available policies"}</option>
            {available.map((choice) => <option key={choice} value={choice}>{choice}</option>)}
          </select>
        ) : (
          <input id={id} className={`${fieldClass} flex-1`} value={pending} placeholder={placeholder}
            onChange={(event) => setPending(event.target.value)} onKeyDown={(event) => {
              if (event.key !== "Enter") return;
              event.preventDefault();
              add();
            }} />
        )}
        <button type="button" disabled={!canAdd} className={buttonClass} aria-label={`Add to ${label.toLowerCase()}`} onClick={add}>
          <Plus size={13} aria-hidden="true" /> Add
        </button>
      </div>
    </div>
  );
}

export function WorkflowRouteEditor({ draft, roles, policies, onChange, disabled, locked }: {
  draft: WorkflowDraft;
  roles: string[];
  policies: string[];
  onChange: (next: WorkflowDraft) => void;
  disabled: boolean;
  locked: boolean;
}) {
  const inspectorId = useId();
  const [selectedId, setSelectedId] = useState<string>();
  const { steps, communication } = draft;
  const index = Math.max(0, steps.findIndex((step) => step.step_id === selectedId));
  const step = steps[index];
  const requiredCheck = locked && step ? gateChecks.get(step.step_id) : undefined;
  const connected = step && communication.edges.some((edge) =>
    edge.from_step_id === step.step_id || edge.to_step_id === step.step_id);
  const update = (changes: Partial<Step>) => {
    onChange({ ...draft, steps: steps.map((item, i) => i === index ? { ...item, ...changes } : item) });
  };
  const add = () => {
    const reservedIds = new Set([
      ...steps.map((item) => item.step_id),
      ...communication.edges.flatMap((edge) => [edge.from_step_id, edge.to_step_id]),
    ]);
    let number = steps.length + 1;
    while (reservedIds.has(`step-${number}`)) number += 1;
    const next: Step = {
      step_id: `step-${number}`,
      role_id: "",
      required_policy_ids: [],
      exclusive_paths: [],
      output_contract: "",
      required_checks: [],
      attempt_limit: 1,
    };
    setSelectedId(next.step_id);
    onChange({ ...draft, steps: [...steps, next] });
  };
  const move = (direction: -1 | 1) => {
    const target = index + direction;
    if (target < 0 || target >= steps.length) return;
    const next = [...steps];
    [next[index], next[target]] = [next[target], next[index]];
    setSelectedId(step.step_id);
    onChange({ ...draft, steps: next });
  };
  const remove = () => {
    if (steps.length <= 1 || connected) return;
    setSelectedId(steps[index + 1]?.step_id ?? steps[index - 1]?.step_id);
    onChange({ ...draft, steps: steps.filter((_, i) => i !== index) });
  };

  return (
    <div className="@container">
      <div className="grid min-w-0 gap-3 @[35rem]:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <section className="min-w-0 rounded-control border border-border bg-page p-2.5" aria-label="Workflow handoff order">
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-semibold text-fg">Handoff order</h3>
            {locked ? (
              <span className="inline-flex items-center gap-1.5 text-kicker text-muted"><LockKeyhole size={12} aria-hidden="true" /> Fixed order</span>
            ) : (
              <button type="button" disabled={disabled} className={buttonClass} onClick={add}><Plus size={13} aria-hidden="true" /> Add step</button>
            )}
          </div>
          {!steps.length && <p className="py-1 text-xs text-muted">Add a step to start the handoff.</p>}
          <ol className="grid max-h-64 @[35rem]:max-h-[30rem] list-none overflow-y-auto px-1 py-1">
            {steps.map((item, i) => {
              const current = i === index;
              return (
                <li key={item.step_id} className="min-w-0">
                  {i > 0 && <ArrowDown size={14} className="ml-4 my-0.5 text-muted" aria-hidden="true" />}
                  <button type="button" aria-pressed={current} aria-controls={inspectorId}
                    onClick={() => setSelectedId(item.step_id)}
                    className={`flex w-full min-w-0 items-center gap-2 rounded-control border px-2 py-1.5 text-left ${current ? "border-accent bg-accent-tint" : "border-border bg-surface hover:border-border-strong"}`}>
                    <span className={`grid size-6 shrink-0 place-items-center rounded-full text-xs font-semibold ${current ? "bg-accent text-white" : "bg-sidebar text-secondary"}`}>{i + 1}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-xs font-semibold" title={item.step_id}>{displayName(item.step_id)}</span>
                      <span className="block truncate text-kicker text-secondary" title={item.role_id}>{displayName(item.role_id) || "Choose a role"}</span>
                    </span>
                    <ChevronRight size={13} className={current ? "shrink-0 text-accent" : "shrink-0 text-muted"} aria-hidden="true" />
                  </button>
                </li>
              );
            })}
          </ol>
        </section>

        {step && (
          <section id={inspectorId} className="min-w-0 space-y-3 rounded-control border border-border bg-surface p-2.5" aria-label={`${step.step_id} settings`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="min-w-0 break-all text-xs font-semibold">Step {index + 1} <span className="ml-1 font-mono font-normal text-muted">{step.step_id}</span></h3>
              {!locked && (
                <div className="flex shrink-0 gap-1" aria-label="Change step order or remove step">
                  <button type="button" className={buttonClass} disabled={disabled || index === 0}
                    onClick={() => move(-1)} aria-label="Move step up" title="Move step up"><ArrowUp size={13} aria-hidden="true" /></button>
                  <button type="button" className={buttonClass} disabled={disabled || index === steps.length - 1}
                    onClick={() => move(1)} aria-label="Move step down" title="Move step down"><ArrowDown size={13} aria-hidden="true" /></button>
                  <button type="button" className={`${buttonClass} enabled:text-fail`} disabled={disabled || steps.length <= 1 || connected}
                    onClick={remove} aria-label="Remove step" title="Remove step"><Trash2 size={13} aria-hidden="true" /></button>
                </div>
              )}
            </div>
            {!locked && connected && <p className="text-xs text-muted">Remove the incoming and outgoing permissions in Communication before removing this step.</p>}
            {requiredCheck && <p className="flex items-start gap-1.5 text-xs text-muted"><LockKeyhole size={12} className="mt-0.5 shrink-0" aria-hidden="true" /> The visual editor locks this review role. The runtime requires its output contract and trusted check.</p>}
            <fieldset key={step.step_id} disabled={disabled} className="min-w-0 space-y-3">
              <div className="grid grid-cols-[minmax(0,1fr)_5.5rem] gap-2">
                <label className="grid min-w-0 gap-1 text-xs font-medium text-secondary">
                  Role (required)
                  <select required aria-invalid={!roles.includes(step.role_id)} className={fieldClass} disabled={Boolean(requiredCheck)} value={step.role_id} onChange={(event) => update({ role_id: event.target.value })}>
                    <option value="" disabled>Choose a role</option>
                    {step.role_id && !roles.includes(step.role_id) && <option value={step.role_id}>{step.role_id} (unavailable)</option>}
                    {roles.map((role) => <option key={role} value={role}>{displayName(role)}</option>)}
                  </select>
                </label>
                <label className="grid min-w-0 gap-1 text-xs font-medium text-secondary">
                  Attempts (required)
                  <input required type="number" min={1} step={1} className={fieldClass} value={step.attempt_limit || ""}
                    onChange={(event) => update({ attempt_limit: Number(event.target.value) })} />
                </label>
              </div>
              <label className="grid min-w-0 gap-1 text-xs font-medium text-secondary">
                Output contract (required)
                <input required aria-invalid={!step.output_contract.trim()} className={`${fieldClass} font-mono`} value={step.output_contract} disabled={Boolean(requiredCheck)}
                  onChange={(event) => update({ output_contract: event.target.value })} />
              </label>
              <ListField label="Required policies" values={step.required_policy_ids} choices={policies} onChange={(required_policy_ids) => update({ required_policy_ids })} />
              <ListField label="Required checks" values={step.required_checks} placeholder="artifact-nonempty" requiredValue={requiredCheck} onChange={(required_checks) => update({ required_checks })} />
              <ListField label="Exclusive paths" values={step.exclusive_paths} placeholder="src/" onChange={(exclusive_paths) => update({ exclusive_paths })} />
              {!!step.workers?.length && <p className="text-xs text-muted">This step has {step.workers.length} worker assignments. Edit them in Markdown.</p>}
            </fieldset>
          </section>
        )}
      </div>
    </div>
  );
}
