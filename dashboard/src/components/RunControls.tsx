import { useEffect, useRef, useState } from "react";
import { Copy, RefreshCw, XCircle } from "lucide-react";
import { StateMark } from "@/components/StateMark";
import { cancelManagedRun, listProposalBlockers, listRunControls, type RunControl, type SessionControl } from "@/lib/api";
import { runStatus } from "@/lib/execution";
import { runRecoveryPrompt } from "@/lib/runControls";

type Lookup = { key: string; runs: RunControl[] | null; sessions: SessionControl[]; openSessions: number; error: string | null };
type Notice = { key: string; type: "success" | "error"; message: string };

function messageFor(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export function useRunControls(organization?: string, proposalId?: string) {
  const key = JSON.stringify([organization, proposalId]);
  const [lookup, setLookup] = useState<Lookup>();
  const [verifyingKey, setVerifyingKey] = useState<string>();
  const [mutation, setMutation] = useState<string>();
  const [notice, setNotice] = useState<Notice>();
  const pendingCancel = useRef(false);
  const reload = useRef<(clear: boolean) => void>(() => {});

  useEffect(() => {
    setLookup(undefined);
    if (!organization) return;
    let active: AbortController | undefined;
    let timer: number | undefined;

    const schedule = () => { timer = window.setTimeout(revalidate, 60_000); };
    const check = async (force: boolean, clear: boolean) => {
      if (!force && active) return;
      window.clearTimeout(timer);
      if (!force && pendingCancel.current) {
        schedule();
        return;
      }
      active?.abort();
      const controller = new AbortController();
      active = controller;
      if (clear) setLookup(undefined);
      setVerifyingKey(key);
      try {
        const result = proposalId
          ? await listProposalBlockers(organization, proposalId, controller.signal)
          : { runs: await listRunControls(organization, {}, controller.signal), sessions: [], openSessions: 0 };
        if (!controller.signal.aborted) setLookup({ key, ...result, error: null });
      } catch (error) {
        if (!controller.signal.aborted) setLookup({ key, runs: null, sessions: [], openSessions: 0, error: messageFor(error) });
      } finally {
        if (!controller.signal.aborted) {
          active = undefined;
          setVerifyingKey(undefined);
          schedule();
        }
      }
    };
    const revalidate = () => void check(false, false);
    reload.current = clear => void check(true, clear);
    void check(true, true);
    window.addEventListener("focus", revalidate);
    return () => {
      active?.abort();
      window.clearTimeout(timer);
      window.removeEventListener("focus", revalidate);
      reload.current = () => {};
    };
  }, [organization, proposalId, key]);

  const cancel = async (run: RunControl) => {
    if (!organization || !run.can_cancel || pendingCancel.current || verifyingKey === key || lookup?.key !== key ||
        !lookup.runs?.includes(run) || !window.confirm(
          `Cancel run ${run.run_id}? This closes the run. Work already dispatched may still finish outside RealityRode.`,
        )) return;
    pendingCancel.current = true;
    setMutation(run.run_id);
    setNotice(undefined);
    let changed = false;
    try {
      await cancelManagedRun(organization, run.reference ?? run.run_id, run.version);
      changed = true;
      setNotice({ key, type: "success", message: `Run ${run.run_id} was cancelled.` });
    } catch (error) {
      setNotice({ key, type: "error", message: `Could not confirm cancellation. ${messageFor(error)}` });
    } finally {
      pendingCancel.current = false;
      reload.current(false);
      setMutation(undefined);
    }
    return changed;
  };

  const current = lookup?.key === key ? lookup : null;
  return {
    runs: current?.runs ?? null,
    sessions: current?.sessions ?? [],
    openSessions: current?.openSessions ?? 0,
    checking: Boolean(organization && !current),
    verifying: verifyingKey === key,
    error: current?.error,
    notice: notice?.key === key ? notice : undefined,
    mutation,
    refresh: () => reload.current(false),
    cancel,
  };
}

const healthLabels: Record<RunControl["health"], string> = {
  current: "Current definitions",
  invalid: "Run configuration invalid",
  unknown: "Definition health unknown",
  attention: "Needs attention",
  ended: "Ended",
};

const actionClass = "rr-focus inline-flex items-center gap-1.5 rounded-control border px-2.5 py-1.5 text-xs font-semibold disabled:opacity-50";

export function RunControlCard({ run, organization, workflowLabel, teamLabel, disabled, cancelling, onCancel }: {
  run: RunControl;
  organization: string;
  workflowLabel: string;
  teamLabel: string;
  disabled: boolean;
  cancelling: boolean;
  onCancel: () => void;
}) {
  const [clipboard, setClipboard] = useState<"copied" | "manual">();
  const status = runStatus(run.status);
  const prompt = runRecoveryPrompt(organization, run);
  const copyLabel = run.can_restart ? "Copy restart prompt" : "Copy recovery prompt";
  const copyPrompt = async () => {
    if (!prompt) return;
    try {
      await navigator.clipboard.writeText(prompt);
      setClipboard("copied");
    } catch {
      setClipboard("manual");
    }
  };

  return (
    <article className="space-y-3 rounded-control border border-border bg-page p-3 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <h4 className="break-words font-semibold">{workflowLabel}</h4>
          <p className="break-all font-mono text-xs text-secondary">{run.run_id}</p>
          {run.reference && <p className="break-all font-mono text-xs text-secondary">Reference {run.reference}</p>}
        </div>
        <StateMark state={status.state} label={status.label} />
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-secondary">
        <span>Team <span className="font-medium text-ink">{teamLabel}</span></span>
        {run.active_step_id && <span>Active step <span className="break-all font-medium text-ink">{run.active_step_id}</span></span>}
        {run.health !== "ended" && <span className={run.health === "current" ? "" : "font-medium text-warn"}>
          {healthLabels[run.health]}
        </span>}
      </div>
      {run.reason && <p className="break-words text-xs text-secondary">{run.reason}</p>}
      {run.block_reason && <p className="break-words text-xs text-secondary">{run.block_reason}</p>}
      {run.revoked && run.can_cancel && <p className="text-xs text-secondary">Cancel this revoked run before attempting a fresh start.</p>}
      {(prompt || run.can_cancel) && <div className="flex flex-wrap items-center gap-2">
        {prompt && <button type="button" className={`${actionClass} border-border text-accent-mid hover:bg-accent-tint`}
          disabled={disabled} onClick={() => void copyPrompt()}>
          <Copy size={14} aria-hidden="true" />{copyLabel}
        </button>}
        {run.can_cancel && <button type="button" className={`${actionClass} border-fail/40 bg-fail-tint text-fail`}
          disabled={disabled} onClick={onCancel}>
          <XCircle size={14} aria-hidden="true" />{cancelling ? "Cancelling…" : "Cancel run"}
        </button>}
        {clipboard === "copied" && <span role="status" className="text-xs text-pass">Copied for chat</span>}
      </div>}
      {clipboard === "manual" && prompt && <label className="block space-y-1 text-xs text-secondary">
        <span role="status">Select and copy this prompt into your chat.</span>
        <textarea readOnly value={prompt} rows={6} onFocus={event => event.currentTarget.select()}
          className="rr-focus block w-full rounded-control border border-border bg-surface p-2 font-mono text-xs text-ink" />
      </label>}
    </article>
  );
}

export function RunCheckHeader({ title, checking, disabled, refresh, subject = "runs" }: {
  title: string; checking: boolean; disabled: boolean; refresh: () => void; subject?: "runs" | "blockers";
}) {
  return <div className="flex flex-wrap items-center justify-between gap-2">
    <h3 className="font-semibold">{title}</h3>
    <button type="button" disabled={checking || disabled} onClick={refresh}
      className={`${actionClass} border-border text-accent-mid hover:bg-accent-tint`}>
      <RefreshCw size={14} aria-hidden="true" className={checking ? "motion-safe:animate-spin" : ""} />
      {checking ? `Checking ${subject}…` : `Refresh ${subject}`}
    </button>
  </div>;
}

export function RunCheckStatus({ controls, subject = "runs" }: {
  controls: ReturnType<typeof useRunControls>; subject?: "runs" | "blockers";
}) {
  return <>
    {controls.notice && <p role={controls.notice.type === "error" ? "alert" : "status"}
      className={`text-sm ${controls.notice.type === "error" ? "text-fail" : "text-pass"}`}>{controls.notice.message}</p>}
    {controls.error && <p role="alert" className="text-sm text-fail">Could not check {subject}. {controls.error}</p>}
    {controls.checking && <p role="status" className="text-sm text-secondary">Checking {subject}…</p>}
  </>;
}
