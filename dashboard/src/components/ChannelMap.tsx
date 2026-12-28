import { useEffect, useRef, useState } from "react";
import { ArrowRightLeft, ArrowRight, Check, MessagesSquare } from "@/components/icons";
import { typeClass } from "./RecordType";
import { channelPairs, channels, messageCounts, stepName, type Grant, type MapProps, type TeamStep } from "@/lib/teamMap";
import { CommunicationGraph } from "./CommunicationGraph";

function Limits({ grant, from, to, count }: { grant: Grant; from: string; to: string; count?: number }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      <span className="font-medium text-fg">{from} → {to}</span>
      {count != null && <strong className="num text-[var(--rr-ink)]">{count} sent</strong>}
      <span>{grant.kinds.join(", ")}</span>
      <span className="text-muted">{grant.max_rounds} rounds · {grant.max_body_bytes} bytes</span>
    </div>
  );
}

// Each connector occupies exactly the space between the two buttons.
// Arrowheads are anchored to the card borders, independent of text wrapping.
function Connector({ both }: { both: boolean }) {
  return (
    <span className="relative block h-0.5 w-full bg-[var(--rr-edge)]" aria-hidden>
      {both && <span className="absolute left-0 top-1/2 -translate-y-1/2 border-y-[5px] border-r-[9px] border-y-transparent border-r-[var(--rr-edge)]" />}
      <span className="absolute right-0 top-1/2 -translate-y-1/2 border-y-[5px] border-l-[9px] border-y-transparent border-l-[var(--rr-edge)]" />
    </span>
  );
}

export function ChannelMap({ flow, selected, stepId, onSelect, onSwitch, onInspect, execution, following }:
  MapProps & {onInspect?: MapProps["onSelect"]}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [kind, setKind] = useState("");
  const [matrix, setMatrix] = useState(false);
  const [focus, setFocus] = useState("");
  // An inspection filter can hide the active step when following resumes.
  useEffect(() => { if (following) setFocus(""); }, [following]);
  const { steps, communication } = flow;
  const links = channels(flow, kind);
  const sent = messageCounts(execution?.run?.message_counts, kind);
  const name = (step: TeamStep) => stepName(flow, step);
  const active = steps.find(s => s.id === stepId) ?? steps.find(s => s.role === selected);
  function focusStep(id: string) {
    setFocus(id);
    const step = steps.find(item => item.id === id);
    if (step) onSelect(step.role, step.id);
  }

  const historical = (execution?.run?.message_counts ?? []).filter(row =>
    row.count > 0 && (!kind || row.kind === kind) && (!focus || row.from === focus || row.to === focus)
    && !links.get(row.from)?.get(row.to)?.kinds.includes(row.kind));
  const hasTraffic = execution?.run?.message_counts?.some(row => row.count > 0);
  if (!communication?.length && !hasTraffic) return (
    <div className="rounded-xl border border-border bg-surface p-4 text-sm">
      <h3 className="font-semibold">{communication ? "No message routes allowed" : "Message permissions unavailable"}</h3>
      <p className="mt-1 text-secondary">
        {communication ? "This workflow denies messages by default and has no exceptions." :
          "This definition has no explicit communication map. Handoffs and rework show where tasks go, without granting messaging rights."}
      </p>
    </div>
  );

  const pairs = channelPairs(flow, links).filter(pair =>
    !focus || pair.from.id === focus || pair.to.id === focus);
  const dense = steps.length >= 5 && steps.length <= 8 && (communication?.length ?? 0) >= steps.length * 2;
  const inspect = active;
  const node = (step: TeamStep) => (
    <button type="button" aria-pressed={active === step} onClick={() => (onInspect ?? onSelect)(step.role, step.id)}
      className={typeClass("role") + " rr-focus min-h-14 rounded-lg border border-[var(--rr-edge)] bg-[var(--rr-tint)] px-2 py-3 text-xs font-semibold text-[var(--rr-ink)] hover:border-accent aria-pressed:border-accent aria-pressed:bg-accent-tint aria-pressed:text-accent-mid sm:text-sm"}>
      {name(step)}
    </button>
  );

  const connections = (
    <ul className="divide-y divide-border px-4">
      {pairs.map(({from, to, forward, reverse}) => (
        <li key={from.id + "/" + to.id} className="space-y-3 py-4">
          <div className="grid grid-cols-[1fr_18%_1fr] items-center">
            {node(from)}<Connector both={Boolean(reverse)} />{node(to)}
          </div>
          <div className="space-y-2 text-secondary">
            <Limits grant={forward} from={name(from)} to={name(to)} count={sent?.(from.id, to.id)} />
            {reverse && <Limits grant={reverse} from={name(to)} to={name(from)} count={sent?.(to.id, from.id)} />}
          </div>
        </li>
      ))}
    </ul>
  );

  return (
    <section className={typeClass("handoff") + " min-w-0 overflow-hidden rounded-xl border border-border bg-surface text-sm"} aria-label="Communication permissions">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border p-4">
        <h3 ref={heading} tabIndex={-1} className="flex scroll-mt-20 items-center gap-2 font-semibold text-[var(--rr-ink)]"><MessagesSquare size={17} />Allowed messages</h3>
        <button type="button" onClick={() => {setMatrix(!matrix); setFocus("");}}
          className="rr-focus rounded-control border border-border px-3 py-1.5 text-xs font-medium hover:border-accent">
          {matrix ? "Show connections" : "Show matrix"}
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-3 bg-page px-4 py-3 text-xs">
        <label>Message type
          <select className="ml-2 rounded-control border border-border bg-surface p-2" value={kind} onChange={e => setKind(e.target.value)}>
            <option value="">All types</option>
            <option value="question">Questions</option>
            <option value="answer">Answers</option>
            <option value="feedback">Feedback</option>
          </select>
        </label>
        {!matrix && <label className="min-w-0 max-w-full">Step
          <select className="ml-2 max-w-[85%] rounded-control border border-border bg-surface p-2"
            value={focus} onChange={e => focusStep(e.target.value)}>
            <option value="">All steps</option>
            {steps.map(step => <option key={step.id} value={step.id}>{name(step)}</option>)}
          </select>
        </label>}
      </div>
      {execution && <p className="px-4 pt-3 text-xs text-secondary">
        {sent ? "Counts show messages recorded in this run for the selected type. Arrows and checks show current permissions."
          : "Message counts are unavailable for this run. Only current permissions are shown."}
      </p>}
      {!communication?.length && <p className="px-4 pt-3 text-xs">
        {communication ? "No message routes are currently allowed." : "Current message permissions are unavailable."}
      </p>}
      {!!historical.length && <div className="mx-4 mt-3 rounded-control border border-border p-3 text-xs">
        <h4 className="font-semibold">Recorded messages without a current grant</h4>
        <ul>{historical.map(row => {
          const from = steps.find(step => step.id === row.from);
          const to = steps.find(step => step.id === row.to);
          return from && to && <li key={JSON.stringify([row.from, row.to, row.kind])} className="mt-1">
            {name(from)} to {name(to)} · {row.kind} · {row.count} sent
          </li>;
        })}</ul>
      </div>}
      {matrix ? (
        <div className="overflow-auto p-3">
          <table className="w-full text-center text-xs">
            <caption className="mb-3 text-left text-secondary">Rows send to columns. A check means the selected message type can be sent.</caption>
            <thead><tr><th scope="col" className="text-left">Sender</th>
              {steps.map((step, i) => <th key={step.id} scope="col" className="p-2" title={name(step)}>
                {i + 1}<span className="sr-only"> {name(step)}</span>
              </th>)}
            </tr></thead>
            <tbody>{steps.map((from, i) => (
              <tr key={from.id}>
                <th scope="row" className="sticky left-0 bg-surface pr-3 text-left font-medium">
                  <button type="button" className={typeClass("role") + " rr-focus min-w-24 py-2 text-left text-[var(--rr-ink)] hover:underline"} onClick={() => {
                    focusStep(from.id);
                    setMatrix(false);
                    heading.current?.focus();
                    heading.current?.scrollIntoView({block: "nearest"});
                  }}>{i + 1}. {name(from)}</button>
                </th>
                {steps.map(to => {
                  const grant = links.get(from.id)?.get(to.id);
                  const count = sent?.(from.id, to.id);
                  return <td key={to.id} className={"min-w-8 border border-border p-2 " +
                    (grant ? "bg-[var(--rr-tint)] text-[var(--rr-ink)]" : "text-muted")}>
                    {grant ? <Check className="mx-auto" aria-hidden={false} aria-label="Allowed" /> : "—"}
                    {count != null && (grant || count > 0) && <span className="num block">{count}<span className="sr-only"> sent</span></span>}
                  </td>;
                })}
              </tr>
            ))}</tbody>
          </table>
          <p className="mt-3 text-xs text-muted">Select a sender to see its incoming and outgoing limits.</p>
        </div>
      ) : <>
        {dense && <CommunicationGraph flow={flow} pairs={pairs} focus={focus} onFocus={focusStep} />}
        {!dense && <div className="flex flex-wrap items-center gap-3 px-4 pt-4 text-xs text-secondary">
          <span className="flex items-center gap-1"><ArrowRight className="text-[var(--rr-ink)]" /> One way</span>
          <span className="flex items-center gap-1"><ArrowRightLeft className="text-[var(--rr-ink)]" /> Both ways</span>
          <span>Unlisted directions are denied.</span>
        </div>}
        {dense && pairs.length > 0 ? <details className="group">
          <summary className="cursor-pointer px-4 py-3 text-xs font-medium text-accent-mid">Message types and limits by direction</summary>
          {connections}
        </details> : connections}
        {!pairs.length && <p className="p-4 text-xs text-muted">No current permissions match these filters.</p>}
        {inspect && (!onInspect || dense) && pairs.some(pair => pair.from === inspect || pair.to === inspect) &&
          <button type="button" className="m-4 mt-1 text-xs font-semibold text-accent-mid hover:underline"
            onClick={() => (onInspect ?? onSwitch)(inspect.role, inspect.id)}>Inspect {name(inspect)} →</button>}
      </>}
    </section>
  );
}
