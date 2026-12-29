import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Activity, CircleAlert, CircleCheck, OctagonAlert, TriangleAlert } from "lucide-react";
import { definitionName, timeLabel } from "@/lib/displayNames";
import { studioRequest } from "@/lib/studioRequest";
import {
  parseWatchdogLimits, scopeWatchdog, watchdogSessions,
  type WatchdogDraft, type WatchdogLimits, type WatchdogProfile, type WatchdogSession,
  type WatchdogSnapshot, type WatchdogTeam, type WatchdogUpdate,
} from "@/lib/watchdog";

const POLL_MS = 15_000;
const NUMBER = new Intl.NumberFormat();
const FIELD = "rr-focus min-w-0 rounded-control border border-border bg-surface px-2.5 py-1.5 text-sm";
const BUTTON = "rr-focus rounded-control px-3 py-1.5 text-xs font-semibold disabled:opacity-50";

const verdicts = {
  reset_or_compact: { label: "Stop required", icon: OctagonAlert, style: "border-fail/30 bg-fail-tint text-fail" },
  warn: { label: "Warning", icon: TriangleAlert, style: "border-warn/40 bg-warn-tint text-warn" },
  ok: { label: "Within limits", icon: CircleCheck, style: "border-border bg-surface-subtle text-secondary" },
};

function SessionStatus({ row, adjust }: { row: WatchdogSession; adjust?: () => void }) {
  const { label, icon: Icon, style } = verdicts[row.verdict];
  const status = row.acknowledged && row.verdict === "ok" ? "Reset acknowledged" : label;
  return (
    <li className={`min-w-0 rounded-control border px-3 py-2.5 ${style}`}>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h4 className="inline-flex items-center gap-1.5 text-xs font-semibold">
          <Icon size={15} aria-hidden="true" /> {status}
        </h4>
        <time className="text-xs text-secondary" dateTime={row.updated_at}>{timeLabel(row.updated_at)}</time>
      </div>
      <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs text-fg sm:grid-cols-4">
        <div className="min-w-0"><dt className="text-secondary">Session</dt><dd className="break-all font-mono">{row.session_id}</dd></div>
        <div><dt className="text-secondary">Workflow</dt><dd className="break-words">{definitionName("workflow", row.workflow_id)}</dd></div>
        <div><dt className="text-secondary">Role</dt><dd className="break-words">{definitionName("role", row.role_id)}</dd></div>
        <div><dt className="text-secondary">Context tokens</dt>
          <dd className="tabular-nums">{row.context_tokens === null ? "Unknown" : NUMBER.format(row.context_tokens)}</dd></div>
      </dl>
      {(row.verdict !== "ok" || row.acknowledged) && <p className="mt-2 text-xs text-secondary">
        Token limits at this check · Warning {NUMBER.format(row.token_warn)} · Reset {NUMBER.format(row.token_limit)}
      </p>}
      {row.reason && <p className="mt-2 text-xs leading-5 text-fg"><span className="font-semibold">Reason</span> · {row.reason}</p>}
      {row.action && <p className="mt-0.5 text-xs leading-5 text-fg">
        <span className="font-semibold">{row.completed ? "Recorded guidance" : "Next action"}</span> · {row.action}
      </p>}
      {adjust && <button type="button" className="rr-focus mt-1.5 text-xs font-semibold underline underline-offset-2"
        onClick={adjust}>Adjust limits for {definitionName("role", row.role_id)}</button>}
    </li>
  );
}

const fields: { key: keyof WatchdogLimits; label: string; min: number; max: number }[] = [
  { key: "token_warn", label: "Warning tokens", min: 1, max: 999_999 },
  { key: "token_limit", label: "Reset tokens", min: 2, max: 1_000_000 },
  { key: "cadence_turns", label: "Monitor cadence (turns)", min: 5, max: 10 },
];

function LimitEditor({ profile, saving, save }: {
  profile: WatchdogProfile;
  saving: boolean;
  save: (update: WatchdogUpdate) => Promise<boolean>;
}) {
  const [inputs, setInputs] = useState<Partial<WatchdogDraft>>({});
  const [error, setError] = useState("");
  const valueFor = (key: keyof WatchdogLimits) => inputs[key] ?? String(profile[key]);
  const dirty = fields.some(({ key }) => valueFor(key) !== String(profile[key]));
  const profileKey = { workflow_id: profile.workflow_id, role_id: profile.role_id };

  async function update(limits: WatchdogLimits | { reset: true }) {
    setError("");
    if (await save({ ...profileKey, ...limits })) setInputs({});
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const limits = parseWatchdogLimits({
      token_warn: valueFor("token_warn"), token_limit: valueFor("token_limit"),
      cadence_turns: valueFor("cadence_turns"),
    });
    if (typeof limits === "string") {
      setError(limits);
      return;
    }
    void update(limits);
  }

  return (
    <form noValidate onSubmit={submit} className="space-y-2.5">
      {profile.invalid && <p role="alert" className="text-xs text-fail">
        Saved limits could not be read. The fields show workflow defaults. Reset or save new limits before retrying.
      </p>}
      <fieldset disabled={saving} className="grid gap-2 sm:grid-cols-3">
        {fields.map(({ key, label, min, max }) => (
          <label key={key} className="grid gap-1 text-xs font-medium text-fg">
            {label}
            <input type="number" min={min} max={max} step={1} className={FIELD} inputMode="numeric"
              value={valueFor(key)} onChange={e => {
                setInputs(current => ({ ...current, [key]: e.target.value }));
                setError("");
              }} />
          </label>
        ))}
      </fieldset>
      {error && <p role="alert" className="text-xs text-fail">{error}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" disabled={saving || !dirty} className={`${BUTTON} bg-accent text-white`}>Save limits</button>
        {profile.overridden && <button type="button" disabled={saving}
          className={`${BUTTON} border border-border bg-surface`} onClick={() => void update({ reset: true })}>
          Reset to defaults
        </button>}
        <span className="text-xs text-secondary">{saving ? "Saving…" : profile.invalid ? "Limits unavailable" : profile.overridden ? "Custom limits" : "Workflow defaults"}</span>
      </div>
    </form>
  );
}

function WatchdogControls({ profiles, saving, save, selection, select, editor }: {
  profiles: WatchdogProfile[];
  selection: { workflow: string; role: string };
  select: (workflow: string, role: string) => void;
  editor: React.RefObject<HTMLDetailsElement | null>;
  saving: boolean;
  save: (update: WatchdogUpdate) => Promise<boolean>;
}) {
  const { workflow, role } = selection;
  const workflows = [...new Set(profiles.map(row => row.workflow_id))];
  const activeWorkflow = workflows.includes(workflow) ? workflow : workflows[0];
  const roles = profiles.filter(row => row.workflow_id === activeWorkflow);
  const profile = roles.find(row => row.role_id === role) ?? roles[0];
  if (!profile) return <p className="text-xs text-secondary">There are no watchdog profiles in this scope.</p>;

  return (
    <details ref={editor} className="rounded-control border border-border bg-page px-3 py-2.5">
      <summary className="rr-focus cursor-pointer text-sm font-semibold">Watchdog limits
        {profiles.some(row => row.invalid) && <span className="ml-2 text-xs text-fail">Settings need attention</span>}
      </summary>
      <p className="mb-3 mt-2 text-xs leading-5 text-secondary">
        Limits apply to this workflow and role across the organization at the next watchdog check. Existing stops still require recovery.
      </p>
      <div className="mb-3 grid gap-2 sm:grid-cols-2">
        <label className="grid gap-1 text-xs font-medium text-fg">
          Workflow
          <select disabled={saving} value={activeWorkflow} className={FIELD}
            onChange={e => select(e.target.value, "")}>
            {workflows.map(id => <option key={id} value={id}>{definitionName("workflow", id)}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-xs font-medium text-fg">
          Role
          <select disabled={saving} value={profile.role_id} className={FIELD} onChange={e => select(activeWorkflow, e.target.value)}>
            {roles.map(({ role_id, invalid }) => <option key={role_id} value={role_id}>
              {definitionName("role", role_id)}{invalid ? " (repair settings)" : ""}
            </option>)}
          </select>
        </label>
      </div>
      <LimitEditor key={`${profile.workflow_id}:${profile.role_id}`} profile={profile} saving={saving} save={save} />
    </details>
  );
}

export function WatchdogPanel({ organization, teamId, team }: {
  organization: string;
  teamId?: string;
  team?: WatchdogTeam;
}) {
  const title = useId();
  const editor = useRef<HTMLDetailsElement>(null);
  const [selection, setSelection] = useState({ workflow: "", role: "" });
  function select(workflow: string, role: string) {
    setSelection({ workflow, role });
    setSaveMessage(undefined);
  }
  function adjust(row: WatchdogSession) {
    select(row.workflow_id, row.role_id);
    if (editor.current) {
      editor.current.open = true;
      editor.current.querySelector("summary")?.focus();
      editor.current.scrollIntoView({ block: "nearest" });
    }
  }
  const [snapshot, setSnapshot] = useState<WatchdogSnapshot>();
  const [readError, setReadError] = useState("");
  const [saveMessage, setSaveMessage] = useState<{ error: boolean; text: string }>();
  const [saving, setSaving] = useState(false);
  const request = useRef<{ controller: AbortController; saving: boolean } | null>(null);

  const refresh = useCallback(async () => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = { controller, saving: false };
    try {
      const data = await studioRequest<WatchdogSnapshot>(organization, "watchdog", undefined, controller.signal);
      if (!controller.signal.aborted) {
        setSnapshot(data);
        setReadError("");
      }
    } catch (error) {
      if (!controller.signal.aborted) setReadError(error instanceof Error ? error.message : "Could not refresh Watchdog.");
    } finally {
      if (request.current?.controller === controller) request.current = null;
    }
  }, [organization]);

  useEffect(() => {
    void refresh();
    const refreshVisible = () => { if (document.visibilityState === "visible") void refresh(); };
    const timer = window.setInterval(refreshVisible, POLL_MS);
    document.addEventListener("visibilitychange", refreshVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshVisible);
      request.current?.controller.abort();
      request.current = null;
    };
  }, [refresh]);

  async function save(update: WatchdogUpdate) {
    if (request.current?.saving) return false;
    request.current?.controller.abort();
    const controller = new AbortController();
    request.current = { controller, saving: true };
    setSaving(true);
    setSaveMessage(undefined);
    try {
      const data = await studioRequest<WatchdogSnapshot>(organization, "watchdog", update, controller.signal);
      if (controller.signal.aborted) return false;
      setSnapshot(data);
      setReadError("");
      setSaveMessage({ error: false, text: "reset" in update
        ? "Workflow defaults restored." : "Limits saved for the next watchdog check." });
      return true;
    } catch (error) {
      if (!controller.signal.aborted) {
        setSaveMessage({ error: true, text: error instanceof Error ? error.message : "Could not save Watchdog limits." });
      }
      return false;
    } finally {
      if (request.current?.controller === controller) {
        request.current = null;
        setSaving(false);
      }
    }
  }

  const scoped = snapshot && scopeWatchdog(snapshot, teamId, team);
  const { current, history } = watchdogSessions(scoped?.sessions ?? []);
  const stops = current.filter(row => row.verdict === "reset_or_compact").length;
  const warnings = current.filter(row => row.verdict === "warn").length;
  const needsAttention = (row: WatchdogSession) => row.verdict !== "ok" || row.acknowledged;
  const alerts = current.filter(needsAttention);
  const otherSessions = current.filter(row => !needsAttention(row));

  return (
    <section aria-labelledby={title} className="mb-4 space-y-3 rounded-control border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={title} className="flex items-center gap-2 text-sm font-semibold text-fg">
          <Activity size={17} aria-hidden="true" className="text-accent-mid" /> Watchdog
        </h2>
        <div className="flex flex-wrap items-center gap-2" role="status">
          {stops > 0 && <span className="rounded-pill bg-fail-tint px-2 py-0.5 text-xs font-semibold text-fail">
            {stops} {stops === 1 ? "stop" : "stops"} required
          </span>}
          {warnings > 0 && <span className="rounded-pill bg-warn-tint px-2 py-0.5 text-xs font-semibold text-warn">
            {warnings} {warnings === 1 ? "warning" : "warnings"}
          </span>}
          {scoped && !readError && stops === 0 && warnings === 0 &&
            <span className="text-xs text-secondary">No active warnings or stops</span>}
        </div>
      </div>

      {readError && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-xs text-fail">
          <CircleAlert size={14} aria-hidden="true" />
          <span>{scoped ? "Showing the last refresh. " : ""}Watchdog unavailable. {readError}</span>
          <button type="button" className="rr-focus font-semibold underline" onClick={() => void refresh()}>Retry</button>
        </div>
      )}
      {!scoped && !readError && <p role="status" className="text-xs text-secondary">Loading Watchdog…</p>}
      {alerts.length > 0 && (
        <section aria-label="Current sessions">
          <h3 className="mb-1.5 text-xs font-semibold text-secondary">Current sessions</h3>
          <ul className="max-h-96 space-y-2 overflow-y-auto">{alerts.map(row => (
            <SessionStatus key={row.session_id} row={row}
              adjust={!saving && scoped?.profiles.some(p => p.workflow_id === row.workflow_id && p.role_id === row.role_id)
                ? () => adjust(row) : undefined} />
          ))}</ul>
        </section>
      )}
      {otherSessions.length > 0 && (
        <details className="rounded-control border border-border px-3 py-2.5">
          <summary className="rr-focus cursor-pointer text-xs font-semibold">Current sessions within limits ({otherSessions.length})</summary>
          <ul className="mt-2 space-y-2">{otherSessions.map(row => <SessionStatus key={row.session_id} row={row} />)}</ul>
        </details>
      )}
      {history.length > 0 && (
        <details className="rounded-control border border-border px-3 py-2.5">
          <summary className="rr-focus cursor-pointer text-xs font-semibold">Completed sessions ({history.length})</summary>
          <ul className="mt-2 space-y-2">{history.map(row => <SessionStatus key={row.session_id} row={row} />)}</ul>
        </details>
      )}
      {scoped && <WatchdogControls profiles={scoped.profiles} saving={saving} save={save}
        editor={editor} selection={selection} select={select} />}
      {saveMessage && <p role={saveMessage.error ? "alert" : "status"}
        className={`text-xs ${saveMessage.error ? "text-fail" : "text-pass"}`}>{saveMessage.text}</p>}
    </section>
  );
}
