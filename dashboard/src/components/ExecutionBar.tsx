import { useState } from "react";
import { Activity, ArrowRight, Clock3, Crosshair } from "@/components/icons";
import { timeLabel } from "@/lib/displayNames";
import { stepName, type TeamFlow } from "@/lib/teamMap";
import type { Execution } from "@/lib/execution";
import { workflowPause } from "@/lib/workflowPause";
import { StateMark } from "./StateMark";
import { typeClass } from "./RecordType";
import { ProjectSources } from "./ProjectSources";

type Props = {
  flow: TeamFlow;
  options: Execution[];
  requested: string;
  execution?: Execution;
  pinned: boolean;
  generatedAt?: string;
  refreshing: boolean;
  refresh: () => void;
  onChange: (key: string) => void;
  follow: () => void;
  history: () => void;
};

const action = "rr-focus inline-flex items-center gap-1 font-semibold text-accent-mid hover:underline";

export function ExecutionBar({ flow, options, requested, execution, pinned, generatedAt, refreshing,
  refresh, onChange, follow, history }: Props) {
  const [filter, setFilter] = useState("");
  const query = filter.trim().toLowerCase();
  const matches = query ? options.filter(item =>
    [item.id, item.session?.workflow_run_id, item.label].some(value => value?.toLowerCase().includes(query))
  ) : options;
  // Keep the active overlay selected while searching for a different run.
  const choices = execution && !matches.includes(execution) ? [execution, ...matches] : matches;
  const current = flow.steps.find(step => step.id === execution?.current);
  const run = execution?.run;
  const session = execution?.session;
  const timestamp = Date.parse(generatedAt ?? "");
  const stale = Number.isFinite(timestamp) && Date.now() - timestamp > 60_000;
  const snapshot = Number.isFinite(timestamp)
    ? new Date(timestamp).toLocaleString(undefined, {dateStyle: "short", timeStyle: "medium"})
    : "Time unavailable";

  return <section aria-label="Run overlay" className={typeClass("run") +
    " mb-4 min-w-0 rounded-xl border border-border bg-surface text-xs"}>
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      {(options.length > 12 || filter) && <div className="flex min-w-0 items-center gap-2">
        <input type="search" aria-label="Find run or session" placeholder="Find run or session"
          value={filter} onChange={event => setFilter(event.target.value)}
          className="rr-focus w-40 min-w-0 rounded-control border border-border bg-page px-2 py-2 text-fg" />
        {query && <span role="status" className="text-secondary">{matches.length} found</span>}
      </div>}
      <label className="flex min-w-0 flex-1 basis-72 items-center gap-2">
        <span className="inline-flex shrink-0 items-center gap-1.5 font-semibold text-[var(--rr-ink)]">
          <Activity />Run overlay
        </span>
        <select className="rr-focus min-w-0 flex-1 truncate rounded-control border border-border bg-page px-2 py-2 text-fg"
          value={requested} onChange={e => {setFilter(""); onChange(e.target.value);}}>
          <option value="">Definition only</option>
          {requested && !execution && <option disabled value={requested}>Run unavailable</option>}
          {choices.map(item => <option key={item.key} value={item.key}>
            {item.label} · {item.id}{item.session?.updated_at && " · " + timeLabel(item.session.updated_at)}
          </option>)}
        </select>
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1 text-secondary">
          <Clock3 size={14} />Snapshot · {snapshot}
        </span>
        <button type="button" className={action} disabled={refreshing} onClick={refresh}>
          {refreshing ? "Refreshing…" : "Refresh"}
        </button>
      </div>
    </div>
    {requested && !execution && <p role="status" className="border-t border-border p-3 text-warn">
      This run is missing or its steps no longer match the selected workflow. Showing the definition only.
    </p>}
    {!requested && !options.length && <p className="px-4 pb-3 text-secondary">
      No matching runs in this snapshot.
    </p>}
    {execution && <div className="space-y-2 border-t border-border px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span role="status" className="inline-flex flex-wrap items-center gap-2">
          <StateMark state={execution.state} label={execution.label} />
          {current && <strong className="text-sm">{stepName(flow, current)}</strong>}
        </span>
        {run && <span className="text-secondary">Revision {run.revision}</span>}
        {session && <span className="text-secondary">Session updated {timeLabel(session.updated_at)}</span>}
        <div className="ml-auto flex flex-wrap gap-3">
          {pinned && current && <button className={action} type="button" onClick={follow}>
            <Crosshair size={14} />Follow current step
          </button>}
          <button className={action} type="button" onClick={history}>Run history <ArrowRight size={14} /></button>
        </div>
      </div>
      {run?.pause_reason && <p className="font-medium text-warn">{workflowPause(run.pause_reason)}</p>}
      {!!run?.pending_checks.length && <p className="text-secondary">Pending checks · {run.pending_checks.join(", ")}</p>}
      {session && <p className="text-secondary">This session records its position only. Individual step outcomes are unavailable.</p>}
      <p className="text-muted">Checks for updates every 10 seconds while visible.
        {stale && <strong className="text-warn"> This snapshot is over a minute old.</strong>}
      </p>
    </div>}
  </section>;
}

export function StepProgress({ step }: {step?: Execution["steps"][string]}) {
  if (!step) return null;
  const count = new Set(step.attempts.map(a => a.attempt)).size;
  return <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
    <StateMark state={step.state} label={step.label} />
    {count > 1 && <span className="text-xs text-secondary">{count} attempts</span>}
  </span>;
}

export function AttemptHistory({ step }: {step?: Execution["steps"][string]}) {
  if (!step?.attempts.length) return null;
  return <section className="space-y-2 text-xs">
    <h4 className="font-semibold">Recorded attempts</h4>
    <ol className="space-y-1.5">
      {step.attempts.map((attempt, i) => <li key={i} className="flex flex-wrap items-center justify-between gap-1">
        <span>Attempt {attempt.attempt} · Rev {attempt.revision}</span>
        <StateMark state={attempt.status === "submitted" ? "wait" :
          attempt.status === "invalidated" ? "attention" : attempt.status} label={attempt.status.replaceAll("_", " ")} />
        {attempt.rejected_submission_id && <span className="w-full text-secondary">Returned {attempt.rejected_submission_id}</span>}
        {attempt.supersedes_submission_id && <span className="w-full text-secondary">Replaces {attempt.supersedes_submission_id}</span>}
        {!!attempt.predecessor_submission_ids.length && <span className="w-full text-secondary">
          Handoff from {attempt.predecessor_submission_ids.join(", ")}
        </span>}
        <div className="w-full"><ProjectSources sources={attempt.project_sources} /></div>
      </li>)}
    </ol>
  </section>;
}
