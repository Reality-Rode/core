import { useState } from "react";
import { displayName } from "@/lib/teamMap";
import type { WorkflowDraft, WorkflowEdge } from "@/lib/workflowDraft";
import { Check } from "./icons";

type Props = { draft: WorkflowDraft; onChange: (next: WorkflowDraft) => void; disabled: boolean };
const field = "rr-focus min-w-0 rounded-control border border-border bg-page px-2.5 py-2 text-sm disabled:opacity-50";
const kinds = ["question", "answer", "feedback"];
const keyOf = (from: string, to: string) => JSON.stringify([from, to]);

export function WorkflowChannelEditor({ draft, onChange, disabled }: Props) {
  const [pair, setPair] = useState<[string, string]>();
  const { steps, communication } = draft;
  const { edges } = communication;
  const grants = new Map(edges.map(edge => [keyOf(edge.from_step_id, edge.to_step_id), edge]));
  const current = pair && grants.get(keyOf(...pair));
  const selected = pair && pair.every(id => steps.some(step => step.step_id === id));
  function update(next: WorkflowEdge[]) {
    onChange({ ...draft, communication: { ...communication, edges: next } });
  }
  function changeKinds(kind: string, add: boolean) {
    if (!pair) return;
    if (!current) {
      update([...edges, { from_step_id: pair[0], to_step_id: pair[1], kinds: [kind], max_rounds: 1, max_body_bytes: 1024 }]);
      return;
    }
    const next = add ? [...current.kinds, kind] : current.kinds.filter(item => item !== kind);
    update(edges.map(edge => edge === current ? { ...edge, kinds: next } : edge));
  }

  return <section className="min-w-0 space-y-3 rounded-xl border border-border bg-surface p-3" aria-labelledby="channel-title">
    <header className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h3 id="channel-title" className="font-semibold text-[var(--rr-ink)]">Communication channels</h3>
        <p className="mt-1 text-xs text-secondary">Rows send to columns. Select a cell to edit one direction. A check marks an allowed route.</p>
      </div>
      <span className="rounded-full bg-page px-2.5 py-1 text-xs text-muted">Denied by default</span>
    </header>
    <div className="rr-focus max-h-[40dvh] overflow-auto rounded-control border border-border" tabIndex={0}
      role="region" aria-label="Scrollable communication matrix">
      <table className="w-full border-collapse text-center text-xs">
        <caption className="sr-only">Communication permissions by sender row and receiver column</caption>
        <thead className="sticky top-0 z-10 bg-surface"><tr>
          <th scope="col" className="sticky left-0 z-10 min-w-32 border-b border-border bg-surface p-2 text-left">Sender ↓ / Receiver →</th>
          {steps.map((step, i) => <th key={step.step_id} scope="col" title={step.role_id}
            className="min-w-16 border-b border-border p-2">
            {i + 1}<span className="block max-w-24 truncate text-[10px] font-normal text-muted">{displayName(step.step_id)}</span>
          </th>)}
        </tr></thead>
        <tbody>{steps.map(({step_id: from, role_id}, i) => <tr key={from}>
          <th scope="row" title={role_id} className="sticky left-0 z-[1] border-b border-border bg-surface p-2 text-left">
            <span className="mr-1 text-muted">{i + 1}.</span>{displayName(from)}
          </th>
          {steps.map(({step_id: to}) => {
            const grant = grants.get(keyOf(from, to));
            const allowed = !!grant?.kinds.length;
            return <td key={to} className="border-b border-l border-border p-1.5">
              {from === to ? <span className="text-muted">—</span> :
                <button type="button" disabled={disabled} aria-pressed={pair?.[0] === from && pair[1] === to}
                  aria-label={`${grant ? "Edit" : "Grant"} communication from ${displayName(from)} to ${displayName(to)}, ${allowed ? "allowed" : "denied"}`}
                  title={displayName(from) + " → " + displayName(to)} onClick={() => setPair([from, to])}
                  className={"rr-focus mx-auto grid size-9 place-items-center rounded-lg border font-semibold aria-pressed:ring-2 aria-pressed:ring-accent " +
                    (allowed ? "border-accent bg-accent-tint text-accent-mid" : "border-transparent text-muted hover:border-border hover:bg-page")}>
                  {allowed ? <Check size={16} aria-hidden /> : "·"}
                </button>}
            </td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
    {selected && pair ? <fieldset disabled={disabled} className="min-w-0 space-y-3 rounded-lg border border-border bg-page p-3">
      <legend className="px-1 text-xs font-semibold text-[var(--rr-ink)]">{displayName(pair[0])} → {displayName(pair[1])}</legend>
      <fieldset className="space-y-1.5">
        <legend className="text-xs font-medium text-secondary">Allowed message types{current ? " (required)" : ""}</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-2">{kinds.map(kind =>
          <label key={kind} className="inline-flex items-center gap-2 text-xs">
            <input type="checkbox" checked={current?.kinds.includes(kind) ?? false}
              onChange={event => changeKinds(kind, event.target.checked)} />{displayName(kind)}
          </label>)}
        </div>
      </fieldset>
      {current ? <>
        {!current.kinds.length && <p className="text-xs text-warn">Select a message type or remove this grant before checking changes.</p>}
        <div className="grid gap-2 sm:grid-cols-2">
          {(["max_rounds", "max_body_bytes"] as const).map(key => <label key={key} className="grid min-w-0 gap-1 text-xs text-secondary">
            {key === "max_rounds" ? "Maximum rounds" : "Maximum body bytes"} (required)
            <input required className={field} type="number" min={1} step={1} value={current[key] || ""}
              onChange={event => update(edges.map(edge => edge === current ? { ...edge, [key]: Number(event.target.value) } : edge))} />
          </label>)}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-secondary">The reverse direction stays unchanged.</p>
          <button type="button" className="rr-focus rounded-control border border-border bg-surface px-3 py-2 text-xs font-semibold text-fail"
            onClick={() => update(edges.filter(edge => edge !== current))}>Remove grant</button>
        </div>
      </> : <p className="text-xs text-secondary">Select a message type to allow this direction.</p>}
    </fieldset> : <p className="text-xs text-secondary">Choose a sender and recipient to inspect message types and limits.</p>}
  </section>;
}

const limits = [
  ["max_corrective_retries_per_edge", "Corrective retries", "How many times can a handoff go back for fixes?"],
  ["max_rejection_events", "Total rejections", "How many rejections can the whole run receive?"],
  ["max_transport_retries", "Transport retries", "How many times can a failed provider connection be retried?"],
] as const;

export function WorkflowBudgetEditor({ draft, onChange, disabled }: Props) {
  const { budgets } = draft;
  return <section className="min-w-0 space-y-3 rounded-xl border border-border bg-surface p-3" aria-labelledby="budget-title">
    <h3 id="budget-title" className="font-semibold text-[var(--rr-ink)]">Retry limits</h3>
    <div className="grid min-w-0 gap-2 sm:grid-cols-3">
      {limits.map(([key, label, help]) => <label key={key}
        className="flex min-w-0 flex-col gap-2 rounded-lg border border-border bg-page p-3 text-xs font-semibold">
        {label} (required)<span className="flex-1 font-normal text-secondary">{help}</span>
        <input required className={field} type="number" min={0} step={1} value={budgets[key] ?? ""} disabled={disabled}
          onChange={event => onChange({ ...draft, budgets: { ...budgets, [key]: event.target.value === "" ? undefined : Number(event.target.value) } })} />
      </label>)}
    </div>
  </section>;
}
