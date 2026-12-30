import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { displayName } from "@/lib/teamMap";

const control = "rr-focus rounded-control border border-border bg-surface p-2 text-xs disabled:opacity-45";

export function SessionWorkflowSteps({ steps, roles, disabled, fixed, onChange }: {
  steps: string[];
  roles: string[];
  disabled: boolean;
  fixed?: boolean;
  onChange: (steps: string[]) => void;
}) {
  if (fixed) return <section className="space-y-3 rounded-xl border border-border bg-surface p-3">
    <h3 className="font-semibold">Game Delivery role order</h3>
    <p className="text-xs text-secondary">These seven steps are fixed. Create a new local session workflow to use a different order.</p>
    <ol className="list-decimal space-y-1 pl-5">{steps.map((id, i) => <li key={i}>{displayName(id)}</li>)}</ol>
  </section>;

  const move = (index: number, direction: -1 | 1) => {
    const next = [...steps];
    [next[index], next[index + direction]] = [next[index + direction], next[index]];
    onChange(next);
  };

  return <fieldset disabled={disabled} className="space-y-3 rounded-xl border border-border bg-surface p-3">
    <legend className="px-1 font-semibold">Session role order</legend>
    <p className="text-xs text-secondary">Add at least one role. The order sets the local session handoffs.</p>
    <ol className="space-y-2">
      {steps.map((role, index) => <li key={index} className="flex flex-wrap items-end gap-2 rounded-control border border-border bg-page p-2">
        <label className="grid min-w-36 flex-1 gap-1 text-xs font-medium text-secondary">
          Step {index + 1} role (required)
          <select required aria-invalid={!roles.includes(role)} value={role} className={control}
            onChange={(event) => onChange(steps.map((previous, i) => i === index ? event.target.value : previous))}>
            <option value="" disabled>Choose a role</option>
            {role && !roles.includes(role) && <option value={role}>{role} (unavailable)</option>}
            {roles.map(id => <option value={id} key={id}>{displayName(id)}</option>)}
          </select>
        </label>
        <div className="flex gap-1">
          <button type="button" className={control} disabled={index === 0} onClick={() => move(index, -1)}
            aria-label={`Move step ${index + 1} up`}><ArrowUp size={14} aria-hidden /></button>
          <button type="button" className={control} disabled={index === steps.length - 1} onClick={() => move(index, 1)}
            aria-label={`Move step ${index + 1} down`}><ArrowDown size={14} aria-hidden /></button>
          <button type="button" className={`${control} text-fail`} onClick={() => onChange(steps.filter((_, i) => i !== index))}
            aria-label={`Remove step ${index + 1}`}><Trash2 size={14} aria-hidden /></button>
        </div>
      </li>)}
    </ol>
    <button type="button" className={`${control} inline-flex items-center gap-1.5`} disabled={!roles.length}
      onClick={() => onChange([...steps, ""])}><Plus size={14} aria-hidden /> Add role</button>
  </fieldset>;
}
