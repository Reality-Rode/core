import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Check, CircleAlert, CircleCheck, CircleMinus, OctagonAlert, Shield, ShieldAlert, TriangleAlert, X } from "lucide-react";
import { definitionName, timeLabel } from "@/lib/displayNames";
import { studioRequest } from "@/lib/studioRequest";
import {
  dismissWatchdogAlerts, parseWatchdogDismissals, parseWatchdogLimits, scopeWatchdog, triageWatchdogAlerts,
  undoWatchdogDismissals, WATCHDOG_DISMISSALS_CHANGED, watchdogAlertKey, watchdogDismissalStorageKey, watchdogSessions,
  type WatchdogAlertVerdict, type WatchdogDraft, type WatchdogLimits, type WatchdogProfile, type WatchdogSession,
  type WatchdogSnapshot, type WatchdogTeam, type WatchdogUpdate,
} from "@/lib/watchdog";

const POLL_MS = 15_000;
const PREVIEW_GRACE_MS = 250;
const NUMBER = new Intl.NumberFormat();
const FIELD = "rr-focus min-w-0 rounded-control border border-border bg-surface px-2.5 py-1.5 text-sm";
const BUTTON = "rr-focus rounded-control px-3 py-1.5 text-xs font-semibold disabled:opacity-50";
const ALL_ALERTS = new Set<WatchdogAlertVerdict>(["reset_or_compact", "warn"]);

const verdicts = {
  reset_or_compact: { label: "Stop required", icon: OctagonAlert, style: "border-fail/30 bg-fail-tint text-fail" },
  warn: { label: "Warning", icon: TriangleAlert, style: "border-warn/40 bg-warn-tint text-warn" },
  ok: { label: "Within limits", icon: CircleCheck, style: "border-border bg-surface-subtle text-secondary" },
};

function SessionStatus({ row, adjust, previous, alertAction }: {
  row: WatchdogSession;
  adjust?: () => void;
  previous?: boolean;
  alertAction?: { label: string; run: () => void };
}) {
  const { label, icon: Icon, style } = row.cancelled
    ? { ...verdicts.ok, label: "Cancelled", icon: CircleMinus } : verdicts[row.verdict];
  const status = row.cancelled ? label : previous ? "Previous warning"
    : row.acknowledged && row.verdict === "ok" ? "Reset acknowledged" : label;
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
        <span className="font-semibold">{row.completed || row.cancelled || previous ? "Recorded guidance" : "Next action"}</span> · {row.action}
      </p>}
      {(adjust || alertAction) && <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1">
        {adjust && <button type="button" className="rr-focus text-xs font-semibold underline underline-offset-2"
          onClick={adjust}>Adjust limits for {definitionName("role", row.role_id)}</button>}
        {alertAction && <button type="button" className="rr-focus text-xs font-semibold underline underline-offset-2"
          aria-label={`${alertAction.label} for session ${row.session_id}`} onClick={alertAction.run}>
          {alertAction.label}
        </button>}
      </div>}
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

type WatchdogPanelProps = {
  organization: string;
  teamId?: string;
  team?: WatchdogTeam;
  // Opens the panel once, then calls onOpened so the caller can drop the request.
  startOpen?: boolean;
  onOpened?: () => void;
};

export function WatchdogPanel(props: WatchdogPanelProps) {
  return <OrganizationWatchdogPanel key={props.organization} {...props} />;
}

function OrganizationWatchdogPanel({ organization, teamId, team, startOpen, onOpened }: WatchdogPanelProps) {
  const title = useId();
  const panelId = useId();
  const bulkFilterNoteId = useId();
  const filters = useRef<HTMLDivElement>(null);
  const shield = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLElement>(null);
  const widget = useRef<HTMLDivElement>(null);
  const previewTimer = useRef<number | undefined>(undefined);
  const [mode, setMode] = useState<"closed" | "preview" | "pinned">("closed");
  const [visibleAlerts, setVisibleAlerts] = useState(ALL_ALERTS);
  const dismissalStorageKey = watchdogDismissalStorageKey(organization);
  const [dismissedAlerts, setDismissedAlerts] = useState(() => {
    try { return parseWatchdogDismissals(window.localStorage.getItem(dismissalStorageKey)); }
    catch { return new Set<string>(); }
  });
  const [dismissalStorageError, setDismissalStorageError] = useState(false);
  const [lastBatch, setLastBatch] = useState<string[]>();
  const [dismissalScope, setDismissalScope] = useState(teamId);
  if (dismissalScope !== teamId) {
    setDismissalScope(teamId);
    setLastBatch(undefined);
  }
  const open = mode !== "closed";

  useEffect(() => {
    if (dismissalStorageError) return;
    function syncDismissals(event: StorageEvent) {
      if (event.key !== null && event.key !== dismissalStorageKey) return;
      try {
        if (event.storageArea === window.localStorage) {
          const previous = parseWatchdogDismissals(event.oldValue);
          const eventDismissals = parseWatchdogDismissals(event.newValue);
          const latest = parseWatchdogDismissals(window.localStorage.getItem(dismissalStorageKey));
          setDismissedAlerts(latest);
          setLastBatch(batch => {
            if (event.key === null) return undefined;
            const remaining = batch?.filter(key =>
              latest.has(key) && !(previous.has(key) && !eventDismissals.has(key)));
            return remaining?.length ? remaining : undefined;
          });
        }
      } catch { setDismissalStorageError(true); }
    }
    window.addEventListener("storage", syncDismissals);
    return () => window.removeEventListener("storage", syncDismissals);
  }, [dismissalStorageKey, dismissalStorageError]);

  function toggleAlertVerdict(verdict: WatchdogAlertVerdict) {
    setVisibleAlerts(current => {
      const next = new Set(current);
      if (next.has(verdict)) next.delete(verdict);
      else next.add(verdict);
      return next;
    });
  }

  function readDismissals() {
    // Another tab's storage event may still be queued when the user clicks.
    if (!dismissalStorageError) {
      try { return parseWatchdogDismissals(window.localStorage.getItem(dismissalStorageKey)); }
      catch { setDismissalStorageError(true); }
    }
    return new Set(dismissedAlerts);
  }

  function writeDismissals(next: Set<string>) {
    setDismissedAlerts(next);
    try {
      window.localStorage.setItem(dismissalStorageKey, JSON.stringify([...next]));
      window.dispatchEvent(new Event(WATCHDOG_DISMISSALS_CHANGED));
      setDismissalStorageError(false);
    } catch {
      setDismissalStorageError(true);
    }
    filters.current?.focus();
  }

  function changeDismissal(row: WatchdogSession, hide: boolean) {
    const key = watchdogAlertKey(row);
    const next = readDismissals();
    if (hide) next.add(key);
    else next.delete(key);
    if (!hide) {
      setLastBatch(batch => {
        const remaining = batch?.filter(item => item !== key);
        return remaining?.length ? remaining : undefined;
      });
    }
    writeDismissals(next);
  }

  function dismissAll(current: WatchdogSession[]) {
    const { dismissed, added } = dismissWatchdogAlerts(current, readDismissals());
    if (added.length) {
      setLastBatch(added);
      writeDismissals(dismissed);
    } else {
      setDismissedAlerts(dismissed);
      filters.current?.focus({ preventScroll: true });
    }
  }

  function undoDismissAll(batch: readonly string[]) {
    const latest = readDismissals();
    setLastBatch(undefined);
    writeDismissals(undoWatchdogDismissals(latest, batch));
  }

  const cancelPreviewTimer = useCallback(() => window.clearTimeout(previewTimer.current), []);
  const dismiss = useCallback((restoreFocus: boolean) => {
    cancelPreviewTimer();
    setMode("closed");
    if (restoreFocus) shield.current?.focus({ preventScroll: true });
  }, [cancelPreviewTimer]);

  useEffect(() => cancelPreviewTimer, [cancelPreviewTimer]);

  useEffect(() => {
    if (!startOpen) return;
    setMode("pinned");
    onOpened?.();
  }, [startOpen, onOpened]);

  useEffect(() => {
    if (mode === "pinned" && !popup.current?.contains(document.activeElement)) {
      closeButton.current?.focus({ preventScroll: true });
    }
  }, [mode]);

  useEffect(() => {
    if (!open) return;
    function handleOutside(event: PointerEvent) {
      if (event.target instanceof Node && !widget.current?.contains(event.target)) dismiss(false);
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      const hasFocus = widget.current?.contains(document.activeElement) ?? false;
      if (hasFocus) event.preventDefault();
      dismiss(hasFocus);
    }
    document.addEventListener("pointerdown", handleOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("pointerdown", handleOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open, dismiss]);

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
  const { current, history, previous } = watchdogSessions(scoped?.sessions ?? [], scoped?.profiles ?? []);
  const { alerts, dismissedAlerts: hiddenAlerts, otherSessions, warnings, stops } =
    triageWatchdogAlerts(current, visibleAlerts, dismissedAlerts);
  const count = stops + warnings;
  const includesFilteredAlerts = count > alerts.filter(row => row.verdict !== "ok").length;
  const stopLabel = `${stops} ${stops === 1 ? "stop" : "stops"} required`;
  const warningLabel = `${warnings} ${warnings === 1 ? "warning" : "warnings"}`;
  const emptyLabel = hiddenAlerts.length ? "No undismissed warnings or stops" : "No active warnings or stops";
  const allAlertsVisible = visibleAlerts.size === ALL_ALERTS.size;
  const status = [
    readError ? (scoped ? "Refresh failed, showing last status" : "Unavailable") : undefined,
    stops ? stopLabel : undefined,
    warnings ? warningLabel : undefined,
    !readError && !scoped ? "Loading" : undefined,
    !readError && scoped && !count ? emptyLabel : undefined,
  ].filter(Boolean).join(", ");
  const ShieldIcon = stops || readError ? ShieldAlert : Shield;
  const shieldStyle = stops || readError ? "border-fail/30 bg-fail-tint text-fail"
    : warnings ? "border-warn/40 bg-warn-tint text-warn" : "border-accent/20 bg-accent-tint text-accent-mid";

  return (
    <div ref={widget} className="fixed right-4 bottom-[max(1rem,env(safe-area-inset-bottom))] z-30"
      onPointerEnter={event => {
        if (event.pointerType !== "mouse") return;
        cancelPreviewTimer();
        setMode(currentMode => currentMode === "closed" ? "preview" : currentMode);
      }}
      onPointerLeave={event => {
        if (event.pointerType !== "mouse" || mode !== "preview") return;
        cancelPreviewTimer();
        previewTimer.current = window.setTimeout(() => {
          setMode(currentMode => currentMode === "preview" ? "closed" : currentMode);
        }, PREVIEW_GRACE_MS);
      }}>
      <button ref={shield} type="button" aria-label={`Watchdog. ${status}`} aria-expanded={open}
        aria-controls={panelId} aria-haspopup="dialog"
        className={`rr-focus relative grid size-12 place-items-center rounded-full border shadow-md transition-shadow hover:shadow-lg ${shieldStyle}`}
        onClick={() => {
          cancelPreviewTimer();
          if (mode === "pinned") dismiss(true);
          else setMode("pinned");
        }}>
        <ShieldIcon size={24} aria-hidden="true" />
        {count > 0 && <span aria-hidden="true"
          className={`absolute -top-1 -right-1 grid h-5 min-w-5 place-items-center rounded-full px-1 text-[11px] font-semibold text-white tabular-nums ring-2 ring-surface ${stops ? "bg-fail" : "bg-warn"}`}>
          {count}
        </span>}
        {readError && <span aria-hidden="true"
          className="absolute -bottom-0.5 -left-0.5 grid size-4 place-items-center rounded-full bg-fail text-[11px] font-semibold text-white ring-2 ring-surface">!</span>}
      </button>

      <section ref={popup} id={panelId} role="dialog" aria-labelledby={title} hidden={!open}
        className="absolute right-0 bottom-full mb-2.5 max-h-[min(38rem,calc(100dvh-max(1rem,env(safe-area-inset-bottom))-5rem))] w-[min(34rem,calc(100vw-2rem))] overflow-y-auto overscroll-contain rounded-xl border border-border-strong bg-surface shadow-xl"
        onFocusCapture={() => {
          cancelPreviewTimer();
          setMode("pinned");
        }}>
        <div className="sticky top-0 z-10 flex min-h-14 items-center justify-between gap-2 border-b border-border bg-surface px-4 py-2">
          <h2 id={title} className="flex items-center gap-2 text-sm font-semibold text-fg">
            <Shield size={18} aria-hidden="true" className="text-accent-mid" /> Watchdog
          </h2>
          <button ref={closeButton} type="button" aria-label="Close Watchdog"
            className="rr-focus grid size-9 place-items-center rounded-control text-secondary hover:bg-page hover:text-fg"
            onClick={() => dismiss(true)}>
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        <div className="space-y-3 p-4">
          {scoped && <>
            <div ref={filters} tabIndex={-1} role="group" aria-label="Filter current alerts by severity"
              className="rr-focus flex flex-wrap items-center gap-2 rounded-control">
              {([
                ["reset_or_compact", stopLabel], ["warn", warningLabel],
              ] as const).map(([verdict, label]) => (
                <button key={verdict} type="button" aria-pressed={visibleAlerts.has(verdict)}
                  className={`rr-focus inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-semibold ${visibleAlerts.has(verdict)
                    ? verdicts[verdict].style : "border-border bg-surface text-secondary"}`}
                  onClick={() => toggleAlertVerdict(verdict)}>
                  <Check size={14} aria-hidden="true" className={visibleAlerts.has(verdict) ? "" : "invisible"} />
                  {label}
                </button>
              ))}
              {!allAlertsVisible && <button type="button" className="rr-focus rounded-control px-2 py-1 text-xs font-semibold underline"
                onClick={() => {
                  setVisibleAlerts(ALL_ALERTS);
                  filters.current?.focus({ preventScroll: true });
                }}>Show all</button>}
            </div>
            <div role="status" className="text-xs text-secondary">
              {count === 0 ? emptyLabel : alerts.every(row => row.verdict === "ok")
                ? "No alerts match the selected severities." : <span className="sr-only">{stopLabel}, {warningLabel}</span>}
            </div>
            {(count > 0 || lastBatch) && (
              <div className="flex flex-wrap items-center gap-2">
                {count > 0 && <button type="button"
                  className={`${BUTTON} border border-border bg-page text-fg hover:bg-surface-subtle`}
                  aria-describedby={includesFilteredAlerts ? bulkFilterNoteId : undefined}
                  onClick={() => dismissAll(current)}>Dismiss all ({count})</button>}
                {lastBatch && <button type="button" className={`${BUTTON} underline`}
                  onClick={() => undoDismissAll(lastBatch)}>Undo dismiss all</button>}
                {includesFilteredAlerts && <span id={bulkFilterNoteId} className="text-xs text-secondary">
                  Includes alerts hidden by severity filters.
                </span>}
              </div>
            )}
          </>}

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
              <ul className="space-y-2">{alerts.map(row => (
                <SessionStatus key={row.session_id} row={row}
                  alertAction={row.verdict === "ok" ? undefined : { label: "Dismiss alert", run: () => changeDismissal(row, true) }}
                  adjust={!saving && scoped?.profiles.some(p => p.workflow_id === row.workflow_id && p.role_id === row.role_id)
                    ? () => adjust(row) : undefined} />
              ))}</ul>
            </section>
          )}
          {hiddenAlerts.length > 0 && (
            <details className="rounded-control border border-border px-3 py-2.5">
              <summary className="rr-focus cursor-pointer text-xs font-semibold">Dismissed alerts ({hiddenAlerts.length})</summary>
              <p className="mt-1.5 text-xs leading-5 text-secondary">
                Dismissals apply in this browser. Stops still require recovery.
              </p>
              <ul className="mt-2 space-y-2">{hiddenAlerts.map(row => (
                <SessionStatus key={row.session_id} row={row}
                  alertAction={{ label: "Restore alert", run: () => changeDismissal(row, false) }} />
              ))}</ul>
            </details>
          )}
          {dismissalStorageError && <p role="status" className="text-xs text-secondary">
            Browser storage is unavailable. Dismissal changes apply until you leave this page.
          </p>}
          {otherSessions.length > 0 && (
            <details className="rounded-control border border-border px-3 py-2.5">
              <summary className="rr-focus cursor-pointer text-xs font-semibold">Current sessions within limits ({otherSessions.length})</summary>
              <ul className="mt-2 space-y-2">{otherSessions.map(row => <SessionStatus key={row.session_id} row={row} />)}</ul>
            </details>
          )}
          {previous.length > 0 && (
            <details className="rounded-control border border-border px-3 py-2.5">
              <summary className="rr-focus cursor-pointer text-xs font-semibold">Previous warnings ({previous.length})</summary>
              <p className="mt-1.5 text-xs leading-5 text-secondary">
                These token warnings were recorded before the warning limit was raised. Their recorded context is below the current warning limit.
              </p>
              <ul className="mt-2 space-y-2">{previous.map(row => <SessionStatus key={row.session_id} row={row} previous />)}</ul>
            </details>
          )}
          {history.length > 0 && (
            <details className="rounded-control border border-border px-3 py-2.5">
              <summary className="rr-focus cursor-pointer text-xs font-semibold">Closed sessions ({history.length})</summary>
              <ul className="mt-2 space-y-2">{history.map(row => <SessionStatus key={row.session_id} row={row} />)}</ul>
            </details>
          )}
          {scoped && <WatchdogControls profiles={scoped.profiles} saving={saving} save={save}
            editor={editor} selection={selection} select={select} />}
          {saveMessage && <p role={saveMessage.error ? "alert" : "status"}
            className={`text-xs ${saveMessage.error ? "text-fail" : "text-pass"}`}>{saveMessage.text}</p>}
        </div>
      </section>
    </div>
  );
}
