import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import {
  loadWorkflow,
  pct,
  type WorkflowPayload,
  type WorkflowSession,
} from "@/lib/api";

function stepBadgeClass(status: string): string {
  if (status === "done") return "border-pass/30 bg-pass-tint text-pass";
  if (status === "current") return "border-accent/40 bg-accent-tint text-accent-mid font-semibold";
  return "border-border bg-page text-muted";
}

export function WorkflowPage() {
  const [payload, setPayload] = useState<WorkflowPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [searchParams, setSearchParams] = useSearchParams();

  useEffect(() => {
    loadWorkflow(Date.now()).then(({ data, error: err }) => {
      setPayload(data);
      if (err) {
        setError(err);
      } else if (data && data.ok === false && data.error) {
        setError(data.error);
      } else {
        setError(null);
      }
      setLoaded(true);
    });
  }, []);

  const sessions: WorkflowSession[] = useMemo(() => {
    if (!payload) return [];
    if (Array.isArray(payload.sessions) && payload.sessions.length > 0) {
      return payload.sessions;
    }
    if (payload.role_id || payload.workflow_id) {
      return [
        {
          session_id: payload.session_id ?? "default",
          task: payload.task ?? "",
          workflow_id: payload.workflow_id ?? "feature-delivery",
          step: payload.step ?? 0,
          role_id: payload.role_id ?? null,
          model_hint: payload.model_hint ?? null,
          turn: payload.turn ?? 0,
          completed: Boolean(payload.completed),
          handoff: payload.handoff ?? "",
          suggested_role: payload.suggested_role ?? null,
          suggestion_confidence: payload.suggestion_confidence ?? null,
          forbidden: payload.forbidden ?? [],
          injected_ids: payload.injected_ids ?? [],
          omitted_ids: payload.omitted_ids ?? [],
          alignment: payload.alignment,
          updated_at: payload.updated_at,
          source: payload.source,
          steps: payload.steps ?? [],
          turns: payload.turns ?? [],
        },
      ];
    }
    return [];
  }, [payload]);

  const requestedId = searchParams.get("session");
  const activeSession = useMemo(() => {
    if (sessions.length === 0) return null;
    if (requestedId) {
      const match = sessions.find((s) => s.session_id === requestedId);
      if (match) return match;
    }
    return sessions[0];
  }, [sessions, requestedId]);

  const handleSelectSession = (sessionId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("session", sessionId);
    setSearchParams(next);
  };

  return (
    <Page
      title="Workflow"
      lede="Active and completed feature-delivery sessions, injected notes, and turn history."
    >
      <ErrorBanner message={error} />

      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !activeSession ? (
        <EmptyState
          title="No workflow sessions yet"
          hint="Run pipeline.export_ui after starting a session."
        />
      ) : (
        <div className="space-y-6 text-sm">
          {/* Session Picker */}
          <div className="flex flex-wrap items-center gap-3 rounded-control border border-border bg-surface p-4">
            <label htmlFor="session-select" className="text-xs font-medium text-muted">
              Session ({sessions.length})
            </label>
            <select
              id="session-select"
              value={activeSession.session_id}
              onChange={(e) => handleSelectSession(e.target.value)}
              className="rounded-control border border-border bg-page px-3 py-1.5 text-sm font-medium"
            >
              {sessions.map((s) => (
                <option key={s.session_id} value={s.session_id}>
                  {s.session_id} ({s.completed ? "completed" : s.role_id ?? `step ${s.step}`})
                </option>
              ))}
            </select>
            <span
              className={`rounded px-2 py-0.5 text-xs font-medium ${
                activeSession.completed
                  ? "bg-pass-tint text-pass"
                  : "bg-accent-tint text-accent-mid"
              }`}
            >
              {activeSession.completed ? "completed" : "in progress"}
            </span>
            {activeSession.source ? (
              <span className="num text-xs text-muted">source: {activeSession.source}</span>
            ) : null}
            {activeSession.updated_at ? (
              <span className="num text-xs text-muted">updated {activeSession.updated_at}</span>
            ) : null}
          </div>

          {/* 6-step Feature Delivery Stepper */}
          {activeSession.steps.length > 0 && (
            <section className="rounded-control border border-border bg-surface p-4">
              <h2 className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
                {activeSession.workflow_id} steps
              </h2>
              <div className="grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-6">
                {activeSession.steps.map((st) => (
                  <div
                    key={`${st.index}-${st.role_id}`}
                    className={`rounded-control border px-3 py-2 text-xs ${stepBadgeClass(st.status)}`}
                  >
                    <div className="num opacity-75">Step {st.index}</div>
                    <div className="mt-0.5 truncate">{st.role_id}</div>
                    <div className="mt-1 text-[11px] uppercase tracking-wide">{st.status}</div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Session Metadata */}
          <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="space-y-3 rounded-control border border-border bg-surface p-4">
              <div>
                <span className="text-xs text-muted">Task</span>
                <div className="mt-0.5 font-medium">{activeSession.task || "—"}</div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <span className="text-xs text-muted">Workflow</span>
                  <div className="font-medium">{activeSession.workflow_id}</div>
                </div>
                <div>
                  <span className="text-xs text-muted">Current role / step</span>
                  <div className="font-medium">
                    {activeSession.role_id ?? "complete"} (step {String(activeSession.step)})
                  </div>
                </div>
                <div>
                  <span className="text-xs text-muted">Turn</span>
                  <div className="num font-medium">{activeSession.turn}</div>
                </div>
                <div>
                  <span className="text-xs text-muted">Suggested role</span>
                  <div className="font-medium">
                    {activeSession.suggested_role ?? "—"}
                    {activeSession.suggestion_confidence != null
                      ? ` (${pct(activeSession.suggestion_confidence)})`
                      : ""}
                  </div>
                </div>
              </div>
              <div>
                <span className="text-xs text-muted">Forbidden actions</span>
                {activeSession.forbidden.length > 0 ? (
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {activeSession.forbidden.map((f) => (
                      <span
                        key={f}
                        className="rounded bg-fail-tint px-2 py-0.5 text-xs text-fail"
                      >
                        {f}
                      </span>
                    ))}
                  </div>
                ) : (
                  <div className="text-muted">None</div>
                )}
              </div>
              <div>
                <span className="text-xs text-muted">In scope</span>
                <div className="font-medium">
                  {activeSession.alignment?.in_scope === true
                    ? "Yes"
                    : activeSession.alignment?.in_scope === false
                      ? "No"
                      : "—"}
                </div>
                {activeSession.alignment?.reasons?.length ? (
                  <ul className="mt-1 list-disc pl-5 text-xs text-secondary">
                    {activeSession.alignment.reasons.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            </div>

            <div className="space-y-3 rounded-control border border-border bg-surface p-4">
              <div>
                <span className="text-xs text-muted">Handoff</span>
                <p className="mt-1 whitespace-pre-wrap text-xs text-secondary">
                  {activeSession.handoff || "No handoff recorded yet."}
                </p>
              </div>
              <div>
                <span className="text-xs text-muted">Injected notes</span>
                {activeSession.injected_ids.length > 0 ? (
                  <ul className="mt-1 list-disc pl-5 text-xs">
                    {activeSession.injected_ids.map((id) => (
                      <li key={id}>{id}</li>
                    ))}
                  </ul>
                ) : (
                  <div className="text-xs text-muted">None</div>
                )}
              </div>
              <div>
                <span className="text-xs text-muted">Left out</span>
                {activeSession.omitted_ids.length > 0 ? (
                  <ul className="mt-1 list-disc pl-5 text-xs">
                    {activeSession.omitted_ids.map((id) => (
                      <li key={id}>{id}</li>
                    ))}
                  </ul>
                ) : (
                  <div className="text-xs text-muted">None</div>
                )}
              </div>
            </div>
          </section>

          {/* Turns History */}
          <section className="rounded-control border border-border bg-surface p-4">
            <h2 className="mb-3 text-sm font-semibold">
              Recorded turns ({activeSession.turns.length})
            </h2>
            {activeSession.turns.length === 0 ? (
              <p className="text-xs text-muted">No live turns matched for this session yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="table-mid w-full text-xs">
                  <thead>
                    <tr className="border-b border-border text-left text-muted">
                      <th className="py-2 pr-3 font-medium">Turn</th>
                      <th className="py-2 pr-3 font-medium">Role</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 font-medium">Score</th>
                      <th className="py-2 pr-3 font-medium">Reason</th>
                      <th className="py-2 font-medium">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activeSession.turns.map((t) => (
                      <tr key={t.id} className="border-b border-border">
                        <td className="num py-2 pr-3">{t.turn ?? t.id}</td>
                        <td className="py-2 pr-3 font-medium">{t.agent_id}</td>
                        <td className={`py-2 pr-3 ${t.passed ? "text-pass" : "text-fail"}`}>
                          {t.passed ? "pass" : "fail"}
                        </td>
                        <td className="num py-2 pr-3">{pct(t.score, 0)}</td>
                        <td className="py-2 pr-3 text-secondary">{t.reason || "—"}</td>
                        <td className="num py-2 text-muted">{t.timestamp ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </Page>
  );
}
