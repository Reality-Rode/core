import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams  } from "react-router-dom";
import { CheckCircle2, CircleDot, MinusCircle } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { TeamExplorer, explorerView } from "@/components/TeamExplorer";
import { ChipList, LegendBar, PaginationBar, StatusBadge } from "@/components/ui";
import {
  loadWorkflow,
  pct,
  type WorkflowPayload,
  type WorkflowSession,
} from "@/lib/api";

const TURNS_PAGE_SIZE = 15;
const LEGACY_WORKFLOW_RUN = "__legacy__";

type ManagedAttempt = {
  step_id: string;
  role_id: string;
  attempt: number;
  revision: number;
  status: string;
  predecessor_submission_ids: string[];
  submission_id: string | null;
  rejected_submission_id: string | null;
  supersedes_submission_id: string | null;
  provider_method: string;
  usage_status: "available" | "unavailable";
};

type ManagedRun = {
  run_id: string;
  workflow_id: string;
  revision: number;
  status: string;
  active_step_id: string | null;
  pause_reason: string | null;
  steps: { step_id: string; role_id: string; status: "done" | "current" | "pending" }[];
  pending_checks: string[];
  attempts: ManagedAttempt[];
};

const PAUSE_REASONS: Record<string, string> = {
  REFUSE_BUDGET: "Retry budget exhausted",
  REFUSE_FINDINGS_OPEN: "Open findings require verification",
  REFUSE_HOOK: "Completion hook failed",
  REFUSE_NO_PREDECESSOR: "No predecessor submission",
  REFUSE_NO_PROGRESS: "Repeated evidence without progress",
  REFUSE_POLICY: "Workflow policy revoked",
  REFUSE_TIMEOUT: "Assignment timed out",
  REFUSE_TRANSPORT: "Provider transport failed",
  cancelled: "Run cancelled",
};

const PROVIDER_METHODS: Record<string, string> = {
  mock: "Offline mock",
  app_server_stdio: "Local Codex App Server (stdio)",
};

function ManagedWorkflow({ run }: { run: ManagedRun }) {
  return (
    <>
      <section className="space-y-4 rounded-control border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">{run.workflow_id}</h2>
          <span className="capitalize text-muted">{run.status.replaceAll("_", " ")}</span>
        </div>
        <dl className="grid gap-3 sm:grid-cols-3">
          <div>
            <dt className="text-xs text-muted">Active step</dt>
            <dd className="font-medium">{run.active_step_id ?? "None"}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted">Revision</dt>
            <dd className="num font-medium">{run.revision}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted">Pending checks</dt>
            <dd>{run.pending_checks.join(", ") || "None"}</dd>
          </div>
          {run.pause_reason && (
            <div className="sm:col-span-3">
              <dt className="text-xs text-muted">Pause reason</dt>
              <dd className="font-medium">{PAUSE_REASONS[run.pause_reason] ?? run.pause_reason}</dd>
            </div>
          )}
        </dl>
        <ol aria-label="Workflow steps" className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {run.steps.map((step) => (
            <li key={step.step_id} className="rounded-control border border-border bg-page px-3 py-2 text-xs">
              <div className="break-words font-medium">{step.step_id}</div>
              <div className="mb-1 break-words text-muted">{step.role_id}</div>
              <StatusBadge status={step.status} />
            </li>
          ))}
        </ol>
      </section>
      <section className="rounded-control border border-border bg-surface p-4">
        <h2 className="mb-3 font-semibold">Attempts ({run.attempts.length})</h2>
        {run.attempts.length === 0 ? (
          <p className="text-xs text-muted">No attempts dispatched yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="table-mid w-full text-left text-xs">
              <thead className="text-muted">
                <tr className="border-b border-border">
                  {["Step", "Attempt", "Revision", "Status", "Submission", "Predecessor", "Provider method", "Usage"].map((heading) => (
                    <th key={heading} scope="col" className="py-2 pr-3 font-medium">{heading}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {run.attempts.map((attempt, index) => (
                  <tr key={`${attempt.step_id}-${index}`} className="border-b border-border">
                    <td className="py-2 pr-3 font-medium">{attempt.step_id}</td>
                    <td className="num py-2 pr-3">{attempt.attempt}</td>
                    <td className="num py-2 pr-3">{attempt.revision}</td>
                    <td className="py-2 pr-3 capitalize">{attempt.status.replaceAll("_", " ")}</td>
                    <td className="py-2 pr-3">
                      {attempt.submission_id ?? "—"}
                      {attempt.supersedes_submission_id && (
                        <div className="text-muted">Replaces {attempt.supersedes_submission_id}</div>
                      )}
                    </td>
                    <td className="py-2 pr-3">
                      {attempt.predecessor_submission_ids.join(", ") || "—"}
                      {attempt.rejected_submission_id && (
                        <div className="text-muted">Rejected {attempt.rejected_submission_id}</div>
                      )}
                    </td>
                    <td className="py-2 pr-3">{PROVIDER_METHODS[attempt.provider_method] ?? "Unavailable"}</td>
                    <td className="py-2 pr-3 capitalize">{attempt.usage_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}

export function WorkflowPage() {
  const [payload, setPayload] = useState<(WorkflowPayload & { managed_runs?: ManagedRun[] }) | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [handoffExpanded, setHandoffExpanded] = useState(false);
  const [turnsPage, setTurnsPage] = useState(1);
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
  const requestedRunId = searchParams.get("run");
  const managedRuns = payload?.managed_runs ?? [];
  const workflowRunIds = [...new Set(sessions.map((s) => s.workflow_run_id).filter((id): id is string => Boolean(id)))].sort();
  const hasLegacySessions = sessions.some((s) => !s.workflow_run_id);
  const requestedSession = sessions.find((s) => s.session_id === requestedId);
  const requestedRunIsValid = requestedRunId === LEGACY_WORKFLOW_RUN
    ? hasLegacySessions
    : Boolean(requestedRunId && (
      workflowRunIds.includes(requestedRunId) || managedRuns.some((run) => run.run_id === requestedRunId)
    ));
  const activeWorkflowRunId = requestedRunIsValid
    ? requestedRunId!
    : requestedSession
      ? requestedSession.workflow_run_id ?? LEGACY_WORKFLOW_RUN
      : managedRuns[0]?.run_id ?? sessions[0]?.workflow_run_id ?? LEGACY_WORKFLOW_RUN;
  const activeManagedRun = managedRuns.find((run) => run.run_id === activeWorkflowRunId);
  const groupSessions = sessions.filter((s) => activeWorkflowRunId === LEGACY_WORKFLOW_RUN
    ? !s.workflow_run_id
    : s.workflow_run_id === activeWorkflowRunId);
  const activeSession = useMemo(() => {
    if (groupSessions.length === 0) return sessions[0] ?? null;
    if (requestedSession && groupSessions.some((s) => s.session_id === requestedSession.session_id)) return requestedSession;
    return groupSessions[0];
  }, [groupSessions, sessions, requestedSession]);

  const handleSelectSession = (sessionId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("session", sessionId);
    const selected = sessions.find((s) => s.session_id === sessionId);
    next.set("run", selected?.workflow_run_id ?? LEGACY_WORKFLOW_RUN);
    setSearchParams(next);
    setHandoffExpanded(false);
    setTurnsPage(1);
  };

  const handleSelectWorkflowRun = (workflowRunId: string) => {
    const selectedSessions = workflowRunId === LEGACY_WORKFLOW_RUN
      ? sessions.filter((s) => !s.workflow_run_id)
      : sessions.filter((s) => s.workflow_run_id === workflowRunId);
    const next = new URLSearchParams(searchParams);
    next.set("run", workflowRunId);
    if (selectedSessions[0]) next.set("session", selectedSessions[0].session_id);
    else next.delete("session");
    setSearchParams(next);
    setHandoffExpanded(false);
    setTurnsPage(1);
  };

  const stepCounts = useMemo(() => {
    const counts = { done: 0, current: 0, pending: 0 };
    if (!activeSession) return counts;
    for (const st of activeSession.steps) {
      if (st.status === "done") counts.done += 1;
      else if (st.status === "current") counts.current += 1;
      else counts.pending += 1;
    }
    return counts;
  }, [activeSession]);

  const turns = activeSession?.turns ?? [];
  const totalTurnPages = Math.max(1, Math.ceil(turns.length / TURNS_PAGE_SIZE));
  const safeTurnsPage = Math.min(turnsPage, totalTurnPages);
  const pagedTurns = useMemo(() => {
    if (turns.length <= TURNS_PAGE_SIZE) return turns;
    const start = (safeTurnsPage - 1) * TURNS_PAGE_SIZE;
    return turns.slice(start, start + TURNS_PAGE_SIZE);
  }, [turns, safeTurnsPage]);

  const handoffText = activeSession?.handoff ?? "";
  const handoffIsLong = handoffText.length > 260 || handoffText.split("\n").length > 4;

  return (
    <Page
      title="Workflow"
      lede="Explore team responsibilities, follow handoffs or inspect a recorded run."
    >
      <ErrorBanner message={error} />

      {loaded && payload?.team_maps && <TeamExplorer maps={payload.team_maps} groups={payload.teams} />}
      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : payload?.team_maps && explorerView(searchParams) !== "runs" ? null
        : !activeSession && !activeManagedRun ? (
        <EmptyState
          title="No workflow sessions yet"
          hint="Run pipeline.export_ui after starting a session."
        />
      ) : (
        <div className="space-y-6 text-sm">
          {/* Session Picker */}
          <div className="flex flex-wrap items-center gap-3 rounded-control border border-border bg-surface p-4">
            <label htmlFor="workflow-run-select" className="text-xs font-medium text-muted">
              Feature / workflow run ({managedRuns.length + workflowRunIds.length + (hasLegacySessions ? 1 : 0)})
            </label>
            <select
              id="workflow-run-select"
              value={activeWorkflowRunId}
              onChange={(e) => handleSelectWorkflowRun(e.target.value)}
              className="rounded-control border border-border bg-page px-3 py-1.5 text-sm font-medium"
            >
              {managedRuns.map((run) => (
                <option key={run.run_id} value={run.run_id}>{run.run_id}</option>
              ))}
              {workflowRunIds.map((runId) => (
                <option key={runId} value={runId}>
                  {runId} ({sessions.filter((s) => s.workflow_run_id === runId).length} role sessions)
                </option>
              ))}
              {hasLegacySessions ? <option value={LEGACY_WORKFLOW_RUN}>Unlinked / legacy sessions ({sessions.filter((s) => !s.workflow_run_id).length})</option> : null}
            </select>
            {!activeManagedRun && activeSession && (
              <>
            <label htmlFor="session-select" className="text-xs font-medium text-muted">
              Role / session ({groupSessions.length})
            </label>
            <select
              id="session-select"
              value={activeSession.session_id}
              onChange={(e) => handleSelectSession(e.target.value)}
              className="rounded-control border border-border bg-page px-3 py-1.5 text-sm font-medium"
            >
              {groupSessions.map((s) => (
                <option key={s.session_id} value={s.session_id}>
                  {s.session_id} ({s.completed ? "completed" : s.role_id ?? `step ${s.step}`})
                </option>
              ))}
            </select>
            <StatusBadge
              status={activeSession.completed ? "done" : "current"}
              label={activeSession.completed ? "completed" : "in progress"}
            />
            {activeSession.source ? (
              <span className="num text-xs text-muted">source: {activeSession.source}</span>
            ) : null}
            {activeSession.updated_at ? (
              <span className="num text-xs text-muted">updated {activeSession.updated_at}</span>
            ) : null}
              </>
            )}
            {payload?.workflows && payload.workflows.length > 0 ? (
              <span className="rounded border border-border bg-page px-2 py-0.5 font-mono text-xs text-secondary">
                {payload.workflows.length} workflow{payload.workflows.length === 1 ? "" : "s"} defined
              </span>
            ) : null}
            <Link
              to="/studio?tab=workflows"
              className="ml-auto rounded-control border border-border bg-page px-2.5 py-1 text-xs font-medium text-accent-mid hover:bg-accent-tint"
            >
              Author Workflows →
            </Link>
          </div>

          {activeManagedRun ? <ManagedWorkflow run={activeManagedRun} /> : activeSession && (
          <>
          {/* 6-step Feature Delivery Stepper */}
          {activeSession.steps.length > 0 && (
            <section className="rounded-control border border-border bg-surface p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">
                  {activeSession.workflow_id} steps
                </h2>
                <LegendBar
                  items={[
                    { label: "Done", icon: CheckCircle2, colorVar: "var(--color-pass)", count: stepCounts.done },
                    { label: "Current", icon: CircleDot, colorVar: "var(--color-accent)", count: stepCounts.current },
                    { label: "Pending", icon: MinusCircle, colorVar: "var(--color-secondary)", count: stepCounts.pending },
                  ]}
                />
              </div>
              <div className="grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-6">
                {activeSession.steps.map((st) => (
                  <div
                    key={`${st.index}-${st.role_id}`}
                    className="rounded-control border border-border bg-page px-3 py-2 text-xs"
                  >
                    <div className="num text-muted">Step {st.index}</div>
                    <div className="mt-0.5 truncate font-medium text-fg">{st.role_id}</div>
                    <div className="mt-1.5">
                      <StatusBadge status={st.status} />
                    </div>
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
                <p
                  className={`mt-1 whitespace-pre-wrap text-xs text-secondary ${
                    handoffExpanded ? "" : "line-clamp-4"
                  }`}
                >
                  {handoffText || "No handoff recorded yet."}
                </p>
                {handoffIsLong ? (
                  <button
                    type="button"
                    onClick={() => setHandoffExpanded((v) => !v)}
                    className="mt-1 text-xs font-medium text-accent-mid hover:underline"
                  >
                    {handoffExpanded ? "Collapse handoff" : "Expand handoff"}
                  </button>
                ) : null}
              </div>
              <div>
                <span className="text-xs text-muted">Injected notes ({activeSession.injected_ids.length})</span>
                <div className="mt-1">
                  <ChipList items={activeSession.injected_ids} limit={5} emptyLabel="None" />
                </div>
              </div>
              <div>
                <span className="text-xs text-muted">Left out ({activeSession.omitted_ids.length})</span>
                <div className="mt-1">
                  <ChipList items={activeSession.omitted_ids} limit={5} emptyLabel="None" />
                </div>
              </div>
            </div>
          </section>

          {/* Turns History */}
          <section className="rounded-control border border-border bg-surface p-4">
            <h2 className="mb-3 text-sm font-semibold">
              Recorded turns ({turns.length})
            </h2>
            {turns.length === 0 ? (
              <p className="text-xs text-muted">No live turns matched for this session yet.</p>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="table-mid w-full text-xs">
                    <thead className="sticky top-0 bg-surface">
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
                      {pagedTurns.map((t) => (
                        <tr key={t.id} className="border-b border-border">
                          <td className="num py-2 pr-3">{t.turn ?? t.id}</td>
                          <td className="py-2 pr-3 font-medium">{t.agent_id}</td>
                          <td className="py-2 pr-3">
                            <StatusBadge status={t.passed ? "passed" : "failed"} label={t.passed ? "pass" : "fail"} />
                          </td>
                          <td className="num py-2 pr-3">{pct(t.score, 0)}</td>
                          <td className="py-2 pr-3 text-secondary">{t.reason || "—"}</td>
                          <td className="num py-2 text-muted">{t.timestamp ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {turns.length > TURNS_PAGE_SIZE ? (
                  <PaginationBar
                    total={turns.length}
                    page={safeTurnsPage}
                    pageSize={TURNS_PAGE_SIZE}
                    onPageChange={setTurnsPage}
                  />
                ) : null}
              </>
            )}
          </section>
          </>
          )}
        </div>
      )}
    </Page>
  );
}
