import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { RefreshCw, XCircle } from "lucide-react";
import { cancelDirectSession, listSessionControls, type SessionControl } from "@/lib/api";
import { definitionName, timeLabel } from "@/lib/displayNames";
import { selectedSessionControl, visibleSessionControls } from "@/lib/sessionControls";
import { useTeamScope } from "@/lib/teamScope";

const actionClass = "rr-focus inline-flex items-center gap-1.5 rounded-control border px-2.5 py-1.5 text-xs font-semibold disabled:opacity-50";

function messageFor(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export function SessionControls({ workflowId, requestedReference }: {
  workflowId: string | null;
  requestedReference: string | null;
}) {
  // The Runs page keys this section by organization, team, and workflow.
  const { organizationId, teamId, groups, snapshot } = useTeamScope();
  const [sessions, setSessions] = useState<SessionControl[]>([]);
  const [selectedReference, setSelectedReference] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string>();
  const [notice, setNotice] = useState<{ message: string; failed: boolean }>();
  const [cancelling, setCancelling] = useState(false);
  const [refreshCount, setRefreshCount] = useState(0);
  const active = useRef(false);
  const pending = useRef(false);

  useLayoutEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    listSessionControls(organizationId, teamId, controller.signal).then(result => {
      if (!controller.signal.aborted) setSessions(result);
    }).catch(problem => {
      if (!controller.signal.aborted) {
        setSessions([]);
        setError(messageFor(problem));
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [organizationId, teamId, refreshCount]);

  const visible = visibleSessionControls(sessions, teamId, workflowId);
  const selected = selectedSessionControl(visible, selectedReference, requestedReference);
  const workflowLabel = (id: string | null) => id ? definitionName("workflow", id) : "No workflow recorded";
  const teamLabel = (id: string | null) => id ? groups.find(team => team.id === id)?.name ?? id : "No team recorded";

  const refresh = () => {
    setLoading(true);
    setError(undefined);
    setRefreshCount(current => current + 1);
  };

  const cancel = async (session: SessionControl) => {
    if (!active.current || pending.current || loading || error || session !== selected || !session.can_cancel ||
        !window.confirm(`Cancel session ${session.session_id} for ${workflowLabel(session.workflow_id)} (${teamLabel(session.team_id)})? Its recorded history will remain. Work already running outside RealityRode may still finish there.`)) return;
    pending.current = true;
    setCancelling(true);
    setNotice(undefined);
    try {
      await cancelDirectSession(organizationId, session);
      if (active.current) setNotice({ failed: false, message: `Session ${session.session_id} was cancelled.` });
    } catch (problem) {
      if (active.current) setNotice({ failed: true, message: `Could not confirm cancellation. ${messageFor(problem)}` });
    } finally {
      pending.current = false;
      if (active.current) {
        refresh();
        snapshot.refresh();
        setCancelling(false);
      }
    }
  };

  return (
    <section id="open-sessions" className="mb-5 space-y-3 rounded-control border border-border bg-surface p-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Open sessions</h3>
        <button type="button" className={`${actionClass} border-border text-accent-mid hover:bg-accent-tint`}
          disabled={loading || cancelling} onClick={refresh}>
          <RefreshCw size={14} aria-hidden="true" className={loading ? "motion-safe:animate-spin" : ""} />
          {loading ? "Checking sessions…" : "Refresh sessions"}
        </button>
      </div>
      <p className="text-xs text-secondary">Cancel sessions from this Studio checkout here. Sessions from linked worktrees are available in history.</p>
      {notice && <p role={notice.failed ? "alert" : "status"} className={notice.failed ? "text-fail" : "text-pass"}>
        {notice.message}
      </p>}
      {error && <p role="alert" className="text-fail">Could not check open sessions. {error} Refresh sessions to retry.</p>}
      {!loading && !error && !visible.length && <p className="text-secondary">No open sessions for this selection.</p>}
      {!loading && !error && !notice && requestedReference && !selected && <p role="status" className="text-secondary">
        This link could not identify a unique open session for this selection.
      </p>}
      {visible.length > 0 &&
        <label className="flex flex-wrap items-center gap-2 text-xs font-medium text-secondary">
          <span>Session ({visible.length})</span>
          <select value={selected?.reference ?? ""} disabled={loading || cancelling}
            className="rr-focus min-w-0 max-w-full rounded-control border border-border bg-page px-3 py-1.5 text-ink"
            onChange={event => setSelectedReference(event.target.value)}>
            <option value="" disabled>Select an open session</option>
            {visible.map(session => <option key={session.reference} value={session.reference}>
              {workflowLabel(session.workflow_id)} · {teamLabel(session.team_id)} · {session.session_id}
              {" · "}{session.updated_at ? timeLabel(session.updated_at) : "Update time unavailable"} · {session.reference}
            </option>)}
          </select>
        </label>
      }
      {selected &&
        <article className="space-y-2 rounded-control border border-border bg-page p-3">
          <h4 className="break-words font-semibold">{workflowLabel(selected.workflow_id)}</h4>
          <p className="break-all font-mono text-xs text-secondary">{selected.session_id}</p>
          <p className="break-all font-mono text-xs text-secondary">Reference {selected.reference}</p>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-secondary">
            <span>Team <span className="font-medium text-ink">{teamLabel(selected.team_id)}</span></span>
            {selected.role_id && <span>Role <span className="font-medium text-ink">{definitionName("role", selected.role_id)}</span></span>}
            {selected.updated_at && <span>Updated {timeLabel(selected.updated_at)}</span>}
          </div>
          {selected.can_cancel && <button type="button" className={`${actionClass} border-fail/40 bg-fail-tint text-fail`}
            disabled={loading || cancelling} onClick={() => void cancel(selected)}>
            <XCircle size={14} aria-hidden="true" />{cancelling ? "Cancelling…" : "Cancel session"}
          </button>}
        </article>
      }
    </section>
  );
}
