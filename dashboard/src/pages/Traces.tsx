import { activityLink, activityView, activityCount, groupWork, membership, outside, useSessionBoard } from "@/lib/featureUse";
import { readingWords } from "@/lib/projectBoard";
import {RecordType} from "@/components/RecordType";
import {Layers} from "@/components/icons";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  Activity,
  ExternalLink,
  GitBranch,
  ListTree,
  Search,
  XCircle,
} from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import {
  ChipList,
  CollapsibleSection,
  Drawer,
  PaginationBar,
  StatusBadge,
  SubTabs,
} from "@/components/ui";
import { TraceDetailView, activitySource, activityTitle, roleTitle } from "@/pages/TraceInspector";
import { isAuthoringAvailable, loadTracesResult, type TraceRow, type TraceSource } from "@/lib/api";
import { useTeamScope } from "@/lib/teamScope";
import { activityWorkflowIds, scopedActivity, scopedTraceRows } from "@/lib/teamMap";
import { activeManagedStep, liveManagedRun, managedMessageTotal, runStatus } from "@/lib/execution";
import { definitionName } from "@/lib/displayNames";
import { ActivityWorkflowFilter } from "@/components/ActivityWorkflowFilter";
import { StateMark } from "@/components/StateMark";
import {
  formatLocalTimestamp,
  parsePatternKey,
  patternKeyOf,
  traceSessionId,
  traceSource,
  traceTurn,
} from "@/lib/tracePatterns";

type StatusFilter = "all" | "pass" | "fail" | "unknown";
type SourceFilter = "all" | TraceSource;

function parseStatus(val: string | null): StatusFilter {
  if (val === "pass" || val === "fail" || val === "unknown") return val;
  return "all";
}

function parseSource(val: string | null): SourceFilter {
  if (val === "live_session" || val === "injector_eval" || val === "runtime_span") {
    return val;
  }
  return "all";
}

function parsePositiveInt(val: string | null, fallback: number): number {
  if (!val) return fallback;
  const n = Number.parseInt(val, 10);
  return Number.isFinite(n) && n >= 1 ? n : fallback;
}

function traceStatus(row: TraceRow): "passed" | "failed" | "unknown" {
  if (row.passed === true) return "passed";
  if (row.passed === false) return "failed";
  return "unknown";
}

type SessionGroup = {
  sessionId: string;
  turns: TraceRow[];
  passedCount: number;
  roles: string[];
  totalSpans: number;
  latestTimestamp: string | null;
};

type PatternGroup = {
  key: string;
  agent: string;
  template: string;
  status: string;
  source: string;
  members: TraceRow[];
  passCount: number;
  failCount: number;
  unknownCount: number;
  minSpans: number;
  maxSpans: number;
};

function PatternGroupCard({
  group,
  onInspect,
}: {
  group: PatternGroup;
  onInspect: (row: TraceRow) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [memberPage, setMemberPage] = useState(1);
  const [memberSize, setMemberSize] = useState(10);

  const memberTotalPages = Math.max(1, Math.ceil(group.members.length / memberSize));
  const safeMemberPage = Math.min(memberPage, memberTotalPages);
  const pageMembers = group.members.slice(
    (safeMemberPage - 1) * memberSize,
    safeMemberPage * memberSize,
  );

  const spanRange =
    group.minSpans === group.maxSpans
      ? `${group.minSpans} ${group.minSpans === 1 ? "step" : "steps"}`
      : `${group.minSpans}–${group.maxSpans} steps`;

  return (
    <div className="rounded-control border border-border bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="truncate text-sm font-semibold text-fg">
              {roleTitle(group.agent)} · {activityTitle(group.members[0])}
            </span>
            <span className="num rounded-full bg-accent-tint px-2 py-0.5 text-xs font-semibold text-accent-mid">
              ×{group.members.length}
            </span>
            <StatusBadge status={group.status === "pass" ? "passed" : group.status === "fail" ? "failed" : "unknown"} />
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-muted">
            <span className="num">
              pass {group.passCount} · fail {group.failCount} · unknown {group.unknownCount}
            </span>
            <span className="num">{spanRange}</span>
            <span>{activitySource[group.source as TraceSource] ?? group.source}</span>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onInspect(group.members[0])}
            className="rounded-control border border-border bg-page px-2.5 py-1 text-xs font-medium text-accent-mid hover:bg-accent-tint"
          >
            Inspect sample
          </button>
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="rounded-control border border-border bg-page px-2.5 py-1 text-xs text-secondary hover:bg-surface"
          >
            {expanded ? "Hide members" : `Show members (${group.members.length})`}
          </button>
        </div>
      </div>

      {expanded ? (
        <div className="mt-3 border-t border-border pt-3">
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-border text-left text-muted">
                  <th className="py-1.5 pr-3 font-medium">Activity</th>
                  <th className="py-1.5 pr-3 font-medium">Role or rule</th>
                  <th className="py-1.5 pr-3 font-medium">Status</th>
                  <th className="py-1.5 pr-3 font-medium">Steps</th>
                  <th className="py-1.5 font-medium">Time</th>
                </tr>
              </thead>
              <tbody>
                {pageMembers.map((m) => (
                  <tr
                    key={m.id}
                    onClick={() => onInspect(m)}
                    className="cursor-pointer border-b border-border last:border-b-0 hover:bg-page/70"
                  >
                    <td className="py-1.5 pr-3 font-mono text-accent-mid">
                      {activityTitle(m)}
                    </td>
                    <td className="py-1.5 pr-3 text-secondary">{roleTitle(m.agent_id)}</td>
                    <td className="py-1.5 pr-3">
                      <StatusBadge status={traceStatus(m)} />
                    </td>
                    <td className="num py-1.5 pr-3 text-secondary">{m.spans?.length ?? 0}</td>
                    <td className="py-1.5 text-muted">{formatLocalTimestamp(m.timestamp)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {group.members.length > memberSize ? (
            <PaginationBar
              total={group.members.length}
              page={safeMemberPage}
              pageSize={memberSize}
              onPageChange={(p) => setMemberPage(p)}
              onPageSizeChange={(sz) => {
                setMemberSize(sz);
                setMemberPage(1);
              }}
            />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function TracesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [allTraces, setTraces] = useState<TraceRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const { snapshot, map, organizationId, groups, preview, scopeQuery, names } = useTeamScope();
  const groupId = searchParams.get("group");
  const workflowId = searchParams.get("flow");
  const scope = { organizationId, groupId, groups, preview };
  const sessions = snapshot.payload?.sessions ?? [];
  const teamRuns = scopedActivity(snapshot.payload?.managed_runs ?? [], scope);
  const { board, reading, error: boardError } = useSessionBoard(preview || !isAuthoringAvailable() ? null : organizationId);
  const activitySearch = activityLink(scopeQuery, searchParams, Boolean(board));
  const index = useMemo(() => board && membership(board.features), [board]);
  const feature = index ? searchParams.get("feature") : null;
  const managedRuns = scopedActivity(snapshot.payload?.managed_runs ?? [], scope, workflowId)
    .filter(run => !feature || (index?.runs.get(run.run_id) ?? outside) === feature);
  managedRuns.sort((a, b) => Number(liveManagedRun(b)) - Number(liveManagedRun(a)));
  const workflows = activityWorkflowIds(scopeQuery ? map : snapshot.payload?.team_maps?.current,
    [...scopedActivity(sessions, scope), ...teamRuns]);
  const traces = useMemo(() => scopedTraceRows(allTraces, snapshot.payload?.sessions ?? [],
    { organizationId, groupId, groups, preview }, workflowId),
  [allTraces, snapshot.payload?.sessions, organizationId, groupId, groups, preview, workflowId]);

  const requested = searchParams.get("view");
  const view = activityView(Boolean(board), requested);
  const q = searchParams.get("q") ?? "";
  const agentFilter = searchParams.get("agent") ?? "all";
  const statusFilter = parseStatus(searchParams.get("status"));
  const sourceFilter = parseSource(searchParams.get("source"));
  const page = parsePositiveInt(searchParams.get("page"), 1);
  const pageSize = parsePositiveInt(searchParams.get("size"), 25);
  const selectedTraceId = searchParams.get("trace");

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    loadTracesResult(signal).then(({ data, error: err }) => {
      if (signal.aborted) return;
      setTraces(data);
      setError(err);
      setLoaded(true);
    });
    return () => controller.abort();
  }, []);

  const updateParams = (patch: Record<string, string | null>, resetPage = false) => {
    const next = new URLSearchParams(searchParams);
    const allSentinels = new Set(["agent", "status", "source"]);
    for (const [k, v] of Object.entries(patch)) {
      if (v == null || v === "") {
        next.delete(k);
      } else if (k === "view" && v === "sessions" && !board) {
        next.delete(k);
      } else if (allSentinels.has(k) && v === "all") {
        next.delete(k);
      } else {
        next.set(k, v);
      }
    }
    if (resetPage) next.delete("page");
    setSearchParams(next, { replace: true });
  };

  const openTrace = (row: TraceRow) => {
    if (typeof window !== "undefined" && window.matchMedia("(min-width: 1024px)").matches) {
      updateParams({ trace: row.id });
    } else {
      navigate(`/traces/${encodeURIComponent(row.id)}${activitySearch}`);
    }
  };

  const agents = useMemo(() => {
    const set = new Set<string>();
    for (const t of traces) {
      if (t.agent_id) set.add(t.agent_id);
    }
    return Array.from(set).sort();
  }, [traces]);

  // Global KPI stats (passed == null is unknown, never fail)
  const kpis = useMemo(() => {
    const sessionIds = new Set<string>();
    const patternKeys = new Set<string>();
    let failures = 0;
    for (const t of traces) {
      const sid = traceSessionId(t);
      if (traceSource(t) === "live_session" && sid) sessionIds.add(sid);
      patternKeys.add(patternKeyOf(t));
      if (t.passed === false) failures++;
    }
    return {
      total: traces.length,
      sessions: sessionIds.size,
      groups: patternKeys.size,
      failures,
    };
  }, [traces]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return traces.filter((t) => {
      if (feature && index?.group([traceSessionId(t) ?? ""]) !== feature) return false;
      if (agentFilter !== "all" && (t.agent_id ?? "") !== agentFilter) return false;
      const src = traceSource(t);
      if (sourceFilter !== "all" && src !== sourceFilter) return false;
      if (statusFilter === "pass" && t.passed !== true) return false;
      if (statusFilter === "fail" && t.passed !== false) return false;
      if (statusFilter === "unknown" && t.passed != null) return false;
      if (needle) {
        const sid = traceSessionId(t) ?? "";
        const hay = `${activityTitle(t)} ${roleTitle(t.agent_id)} ${t.id} ${t.name ?? ""} ${t.agent_id ?? ""} ${t.task_id ?? ""} ${t.reason ?? ""} ${sid} ${src}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });
  }, [traces, q, agentFilter, statusFilter, sourceFilter, names, index, feature]);

  const { sessionGroups, unassignedLive, nonSessionCounts } = useMemo(() => {
    const bySession = new Map<string, TraceRow[]>();
    const unassigned: TraceRow[] = [];
    const counts: Record<"injector_eval" | "runtime_span", number> = {
      injector_eval: 0,
      runtime_span: 0,
    };

    for (const row of filtered) {
      const src = traceSource(row);
      if (src === "live_session") {
        const sid = traceSessionId(row);
        if (sid) {
          const list = bySession.get(sid) ?? [];
          list.push(row);
          bySession.set(sid, list);
        } else {
          unassigned.push(row);
        }
      } else if (src === "injector_eval") {
        counts.injector_eval++;
      } else {
        counts.runtime_span++;
      }
    }

    const groups: SessionGroup[] = Array.from(bySession.entries()).map(([sessionId, rows]) => {
      const turns = [...rows].sort((a, b) => {
        const ta = traceTurn(a);
        const tb = traceTurn(b);
        if (ta != null && tb != null && ta !== tb) return ta - tb;
        if (ta != null && tb == null) return -1;
        if (ta == null && tb != null) return 1;
        return (a.timestamp ?? "").localeCompare(b.timestamp ?? "") || a.id.localeCompare(b.id);
      });
      const roleSet = new Set<string>();
      let passedCount = 0;
      let totalSpans = 0;
      let latestTimestamp: string | null = null;
      for (const r of turns) {
        if (r.agent_id) roleSet.add(r.agent_id);
        if (r.passed === true) passedCount++;
        totalSpans += r.spans?.length ?? 0;
        if (r.timestamp && (!latestTimestamp || r.timestamp > latestTimestamp)) {
          latestTimestamp = r.timestamp;
        }
      }
      return {
        sessionId,
        turns,
        passedCount,
        roles: Array.from(roleSet),
        totalSpans,
        latestTimestamp,
      };
    });

    groups.sort(
      (a, b) =>
        (b.latestTimestamp ?? "").localeCompare(a.latestTimestamp ?? "") ||
        a.sessionId.localeCompare(b.sessionId),
    );

    return { sessionGroups: groups, unassignedLive: unassigned, nonSessionCounts: counts };
  }, [filtered]);

  const patternGroups = useMemo<PatternGroup[]>(() => {
    const byKey = new Map<string, TraceRow[]>();
    for (const row of filtered) {
      const key = patternKeyOf(row);
      const list = byKey.get(key) ?? [];
      list.push(row);
      byKey.set(key, list);
    }

    const groups: PatternGroup[] = Array.from(byKey.entries()).map(([key, members]) => {
      const parsed = parsePatternKey(key);
      let passCount = 0;
      let failCount = 0;
      let unknownCount = 0;
      let minSpans = Infinity;
      let maxSpans = 0;
      for (const m of members) {
        if (m.passed === true) passCount++;
        else if (m.passed === false) failCount++;
        else unknownCount++;
        const sc = m.spans?.length ?? 0;
        if (sc < minSpans) minSpans = sc;
        if (sc > maxSpans) maxSpans = sc;
      }
      return {
        key,
        agent: parsed.agent,
        template: parsed.template,
        status: parsed.status,
        source: parsed.source,
        members,
        passCount,
        failCount,
        unknownCount,
        minSpans: minSpans === Infinity ? 0 : minSpans,
        maxSpans,
      };
    });

    groups.sort((a, b) => b.members.length - a.members.length || a.key.localeCompare(b.key));
    return groups;
  }, [filtered]);

  const filteringSessions = Boolean(groupId || workflowId || q.trim() || agentFilter !== "all" ||
    statusFilter !== "all" || sourceFilter !== "all");
  const byFeature = index ? groupWork(sessionGroups, session => index.group([session.sessionId])) : [];
  const activeTotal = view === "features" ? byFeature.length :
    view === "sessions"
      ? sessionGroups.length
      : view === "groups"
        ? patternGroups.length
        : filtered.length;
  const totalPages = Math.max(1, Math.ceil(activeTotal / pageSize));
  const safePage = Math.min(page, totalPages);

  const start = (safePage - 1) * pageSize;
  const pagedSessions = sessionGroups.slice(start, start + pageSize);
  const sections: [string, SessionGroup[]][] = view === "features"
    ? byFeature.slice(start, start + pageSize) : [["", pagedSessions]];
  const pagedPatterns = patternGroups.slice((safePage - 1) * pageSize, safePage * pageSize);
  const pagedAll = filtered.slice((safePage - 1) * pageSize, safePage * pageSize);

  const selectedTrace = useMemo(
    () => {const matches=selectedTraceId ? traces.filter(t=>t.id===selectedTraceId) : [];return matches.length===1?matches[0]:null;},
    [traces, selectedTraceId],
  );

  return (
    <Page title="Activity history" lede="Find a session, follow its steps or compare similar work. Completion markers record progress only.">
      <ErrorBanner message={error} />
      <ErrorBanner message={snapshot.error} />
      {loaded && selectedTraceId && !selectedTrace && <p role="status">This activity reference is missing or ambiguous. <button className="underline" onClick={()=>updateParams({trace:null})}>Return to the list</button></p>}

      {!preview && <section aria-labelledby="managed-activity" className="mb-4 rounded-control border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="managed-activity" className="text-sm font-semibold">Managed workflow runs ({managedRuns.length})</h2>
          <ActivityWorkflowFilter workflows={workflows} value={workflowId ?? ""}
            onChange={value => updateParams({ flow: value, trace: null }, true)} />
        </div>
        {managedRuns.length ? <ul className="mt-3 max-h-80 divide-y divide-border overflow-auto">
          {managedRuns.map(run => {
            const status = runStatus(run.status);
            const step = activeManagedStep(run);
            const messages = managedMessageTotal(run);
            const href = new URLSearchParams(scopeQuery);
            href.set("flow", run.workflow_id);
            href.set("run", run.run_id);
            return <li key={run.run_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs text-secondary">
              <div className="min-w-0 break-words">
                <Link className="rr-focus block font-semibold text-accent-mid hover:underline" to={`/workflow?${href}`}>
                  {definitionName("workflow", run.workflow_id)} · {run.run_id}
                </Link>
                <span>{step && `${definitionName("role", step.role_id)} · `}{run.attempts.length} {run.attempts.length === 1 ? "attempt" : "attempts"}
                  {messages != null && ` · ${messages} ${messages === 1 ? "message" : "messages"}`}</span>
              </div>
              <StateMark state={status.state} label={status.label} />
            </li>;
          })}
        </ul> : <p className="mt-2 text-xs text-muted">{snapshot.loaded ? "No managed runs match this selection." : "Loading managed runs…"}</p>}
      </section>}

      {/* 4-KPI strip */}
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <button
          type="button"
          onClick={() => updateParams({ view: "all", status: null, source: null }, true)}
          className="rounded-control border border-border bg-surface p-3 text-left transition hover:border-border-strong"
        >
          <div className="flex items-center justify-between text-xs text-muted">
            <span>Total records</span>
            <Activity size={14} className="text-accent-mid" />
          </div>
          <div className="num mt-1 text-2xl font-semibold text-fg">{kpis.total}</div>
        </button>

        <button
          type="button"
          onClick={() => updateParams({ view: "sessions" }, true)}
          className="rounded-control border border-border bg-surface p-3 text-left transition hover:border-border-strong"
        >
          <div className="flex items-center justify-between text-xs text-muted">
            <span>Sessions</span>
            <GitBranch size={14} className="text-accent-mid" />
          </div>
          <div className="num mt-1 text-2xl font-semibold text-fg">{kpis.sessions}</div>
        </button>

        <button
          type="button"
          onClick={() => updateParams({ view: "groups" }, true)}
          className="rounded-control border border-border bg-surface p-3 text-left transition hover:border-border-strong"
        >
          <div className="flex items-center justify-between text-xs text-muted">
            <span>Similar groups</span>
            <ListTree size={14} className="text-accent-mid" />
          </div>
          <div className="num mt-1 text-2xl font-semibold text-fg">{kpis.groups}</div>
        </button>

        <button
          type="button"
          onClick={() => updateParams({ view: "all", status: "fail", source: null }, true)}
          className="rounded-control border border-border bg-surface p-3 text-left transition hover:border-border-strong"
        >
          <div className="flex items-center justify-between text-xs text-muted">
            <span>Failures</span>
            <XCircle size={14} className={kpis.failures > 0 ? "text-fail" : "text-muted"} />
          </div>
          <div className={`num mt-1 text-2xl font-semibold ${kpis.failures > 0 ? "text-fail" : "text-fg"}`}>
            {kpis.failures}
          </div>
        </button>
      </div>

      {reading && <p role="status">{readingWords(reading)}</p>}
      {boardError && <p role="status">{boardError}</p>}
      <SubTabs
        ariaLabel="Trace view mode"
        active={view}
        onChange={(id) => updateParams({ view: id }, true)}
        tabs={[
          ...(board ? [{ id: "features", label: "Features", count: byFeature.length }] : []),
          { id: "sessions", label: "Sessions", count: sessionGroups.length },
          { id: "groups", label: "Similar groups", count: patternGroups.length },
          { id: "all", label: "All activity", count: filtered.length },
        ]}
        className="mb-4"
      />

      {/* Filters bar */}
      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-control border border-border bg-surface p-3">
        <div className="relative min-w-[200px] flex-1">
          <Search
            size={14}
            className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted"
          />
          <input
            type="search"
            value={q}
            onChange={(e) => updateParams({ q: e.target.value || null }, true)}
            placeholder="Search activity, session, role or task…"
            aria-label="Search traces"
            className="w-full rounded-control border border-border bg-page py-1.5 pl-8 pr-2.5 text-sm text-fg placeholder:text-muted focus:border-accent focus:outline-none"
          />
        </div>

        <select
          aria-label="Filter by source"
          value={sourceFilter}
          onChange={(e) => updateParams({ source: e.target.value }, true)}
          className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs text-fg"
        >
          <option value="all">All sources</option>
          <option value="live_session">Live session</option>
          <option value="injector_eval">Practice check</option>
          <option value="runtime_span">System step</option>
        </select>

        <select
          aria-label="Filter by agent"
          value={agentFilter}
          onChange={(e) => updateParams({ agent: e.target.value }, true)}
          className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs text-fg"
        >
          <option value="all">All roles and rules</option>
          {agents.map((a) => (
            <option key={a} value={a}>
              {roleTitle(a)}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => updateParams({ status: e.target.value }, true)}
          className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs text-fg"
        >
          <option value="all">All statuses</option>
          <option value="pass">Passed</option>
          <option value="fail">Failed</option>
          <option value="unknown">Unknown</option>
        </select>

        {board && <select aria-label="Filter by feature" value={feature ?? ""}
          className="max-w-full rounded-control border border-border bg-page px-2.5 py-1.5 text-xs text-fg"
          onChange={e => updateParams({ feature: e.target.value }, true)}>
          <option value="">All features</option>
          {index && groupWork(board.features, f => f.project_id).map(([projectId, features]) => {
            const options = features.map(f => <option key={f.id} value={f.id}>{index.title(f.id)}</option>);
            const project = index.project(features[0].id);
            return project ? <optgroup key={projectId} label={project}>{options}</optgroup> : options;
          })}
          {feature && feature !== outside && !board.features.some(f => f.id === feature) &&
            <option value={feature}>Feature no longer available</option>}
          <option value={outside}>{outside}</option>
        </select>}
        {(feature || q || agentFilter !== "all" || statusFilter !== "all" || sourceFilter !== "all") ? (
          <button
            type="button"
            onClick={() => updateParams({ q: null, agent: null, status: null, source: null, ...(board && { feature: null }) }, true)}
            className="rounded-control border border-border px-2.5 py-1.5 text-xs text-secondary hover:bg-page"
          >
            Reset
          </button>
        ) : null}
      </div>

      {!loaded ? (
        <p className="text-sm text-muted">Loading activity…</p>
      ) : filtered.length === 0 ? (
        <EmptyState
          title="No matching activity"
          hint="Clear the filters or check when activity was last updated."
        />
      ) : view === "sessions" || view === "features" ? (
        <div className="space-y-4">
          {/* Non-session source pills */}
          {(nonSessionCounts.injector_eval > 0 || nonSessionCounts.runtime_span > 0) ? (
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
              <span>Other sources:</span>
              {nonSessionCounts.injector_eval > 0 ? (
                <button
                  type="button"
                  onClick={() => updateParams({ view: "all", source: "injector_eval" }, true)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1 text-xs text-secondary hover:border-accent hover:text-accent-mid"
                >
                  <span>Practice checks</span>
                  <span className="num rounded-full bg-page px-1.5 py-0.5 text-[11px] text-muted">
                    {nonSessionCounts.injector_eval}
                  </span>
                </button>
              ) : null}
              {nonSessionCounts.runtime_span > 0 ? (
                <button
                  type="button"
                  onClick={() => updateParams({ view: "all", source: "runtime_span" }, true)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1 text-xs text-secondary hover:border-accent hover:text-accent-mid"
                >
                  <span>System steps</span>
                  <span className="num rounded-full bg-page px-1.5 py-0.5 text-[11px] text-muted">
                    {nonSessionCounts.runtime_span}
                  </span>
                </button>
              ) : null}
            </div>
          ) : null}

          {pagedSessions.length === 0 && unassignedLive.length === 0 ? (
            <EmptyState
              title="No live sessions in this filter"
              hint="Select All activity to include records outside live sessions."
            />
          ) : (
            <>
              <div className="space-y-3">
                {sections.map(([id, members]) => {
                  const content = members.map((sg) => (
                  <CollapsibleSection
                    key={sg.sessionId}
                    title={activityTitle(sg.turns[0])}
                    icon={Layers}
                    defaultOpen={members.length <= 3}
                    summary={
                      <>
                        <span className="num rounded bg-page px-1.5 py-0.5 text-[11px] font-medium text-secondary">
                          {sg.passedCount}/{sg.turns.length} passed
                        </span>
                        {board
                          ? <span className="min-w-0 text-xs [overflow-wrap:anywhere]">{sg.roles.map(roleTitle).join(", ")}</span>
                          : <ChipList items={sg.roles.map(roleTitle)} limit={3} />}
                        <span className="num text-[11px] text-muted">
                          {sg.totalSpans} {sg.totalSpans === 1 ? "step" : "steps"}
                        </span>
                        <span className="text-[11px] text-muted">
                          {formatLocalTimestamp(sg.latestTimestamp)}
                        </span>
                      </>
                    }
                  >
                    <details className="mb-2 break-all text-xs text-secondary"><summary className="cursor-pointer">Session reference</summary>{sg.sessionId}</details>
                    <ol className="space-y-1.5">
                      {sg.turns.map((row, idx) => {
                        const turnNum = traceTurn(row);
                        return (
                          <li key={row.id}>
                            <button
                              type="button"
                              onClick={() => openTrace(row)}
                              className="flex w-full flex-wrap items-center justify-between gap-2 rounded-control border border-border bg-page px-3 py-2 text-left text-xs transition hover:border-accent"
                            >
                              <div className="flex min-w-0 flex-wrap items-center gap-2">
                                <span className="num font-mono font-semibold text-fg">
                                  Turn {turnNum ?? idx + 1}
                                </span>
                                <span className="text-muted">→</span>
                                <span className="rounded border border-border bg-surface px-1.5 py-0.5 font-mono text-[11px] text-secondary">
                                  {roleTitle(row.agent_id)}
                                </span>
                                <StatusBadge status={traceStatus(row)} />
                                {row.task_id ? (
                                  <span className="max-w-md truncate text-muted">
                                    {activityTitle(row)}
                                  </span>
                                ) : null}
                              </div>
                              <div className="flex items-center gap-3 text-muted">
                                <span className="num">
                                  {row.spans?.length ?? 0}{" "}
                                  {(row.spans?.length ?? 0) === 1 ? "step" : "steps"}
                                </span>
                                <span>{formatLocalTimestamp(row.timestamp)}</span>
                              </div>
                            </button>
                          </li>
                        );
                      })}
                    </ol>
                  </CollapsibleSection>
                  ));
                  return id ? <CollapsibleSection className="[overflow-wrap:anywhere]" key={id} title={index!.title(id)}
                    defaultOpen={sections.length <= 3} summary={<span className="text-xs font-normal text-secondary">
                      {index!.project(id) && <span className="block">{index!.project(id)}</span>}
                      {activityCount(members.length, index!.sessionCount(id), filteringSessions)}
                    </span>}>
                    <div className="space-y-3">{content}</div>
                  </CollapsibleSection> : content;
                })}
              </div>

              {unassignedLive.length > 0 ? (
                <CollapsibleSection
                  title="Unassigned live runs"
                  defaultOpen={pagedSessions.length === 0}
                  summary={
                    <span className="num rounded bg-page px-1.5 py-0.5 text-[11px] text-muted">
                      {unassignedLive.length}
                    </span>
                  }
                >
                  <div className="space-y-1.5">
                    {unassignedLive.map((row) => (
                      <button
                        key={row.id}
                        type="button"
                        onClick={() => openTrace(row)}
                        className="flex w-full flex-wrap items-center justify-between gap-2 rounded-control border border-border bg-page px-3 py-2 text-left text-xs hover:border-accent"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-accent-mid">{activityTitle(row)}</span>
                          <span className="text-secondary">{roleTitle(row.agent_id)}</span>
                          <StatusBadge status={traceStatus(row)} />
                        </div>
                        <span className="num text-muted">
                          {row.spans?.length ?? 0} spans · {formatLocalTimestamp(row.timestamp)}
                        </span>
                      </button>
                    ))}
                  </div>
                </CollapsibleSection>
              ) : null}

              {activeTotal > pageSize ? (
                <PaginationBar
                  total={activeTotal}
                  page={safePage}
                  pageSize={pageSize}
                  onPageChange={(p) => updateParams({ page: p > 1 ? String(p) : null })}
                  onPageSizeChange={(sz) =>
                    updateParams({ size: sz === 25 ? null : String(sz) }, true)
                  }
                />
              ) : null}
            </>
          )}
        </div>
      ) : view === "groups" ? (
        <div className="space-y-3">
          {pagedPatterns.map((pg) => (
            <PatternGroupCard key={pg.key} group={pg} onInspect={openTrace} />
          ))}
          <PaginationBar
            total={patternGroups.length}
            page={safePage}
            pageSize={pageSize}
            onPageChange={(p) => updateParams({ page: p > 1 ? String(p) : null })}
            onPageSizeChange={(sz) => updateParams({ size: sz === 25 ? null : String(sz) }, true)}
          />
        </div>
      ) : (
        <div className="rounded-control border border-border bg-surface p-3">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-muted">
                  <th className="py-2 pr-3 font-medium">Trace</th>
                  <th className="py-2 pr-3 font-medium">Source</th>
                  <th className="py-2 pr-3 font-medium">Role or rule</th>
                  <th className="py-2 pr-3 font-medium">Status</th>
                  <th className="py-2 pr-3 font-medium">Steps</th>
                  <th className="py-2 pr-3 font-medium">Time</th>
                  <th className="py-2 font-medium">Turn</th>
                </tr>
              </thead>
              <tbody>
                {pagedAll.map((row) => {
                  const src = traceSource(row);
                  return (
                    <tr
                      key={row.id}
                      onClick={() => openTrace(row)}
                      className="cursor-pointer border-b border-border last:border-b-0 hover:bg-page/70"
                    >
                      <td className="py-2 pr-3 font-mono text-xs text-accent-mid">
                        <button type="button" onClick={e=>{e.stopPropagation();openTrace(row);}} className="text-left underline">{activityTitle(row)}</button>
                      </td>
                      <td className="py-2 pr-3 text-xs text-muted">
                        <RecordType kind={src==="injector_eval"?"check":src==="live_session"?"run":"system"} compact/>
                      </td>
                      <td className="py-2 pr-3 text-xs text-secondary">{roleTitle(row.agent_id)}</td>
                      <td className="py-2 pr-3">
                        <StatusBadge status={traceStatus(row)} />
                      </td>
                      <td className="num py-2 pr-3 text-xs text-secondary">
                        {row.spans?.length ?? 0}
                      </td>
                      <td className="whitespace-nowrap py-2 pr-3 text-xs text-muted">
                        {formatLocalTimestamp(row.timestamp)}
                      </td>
                      <td className="max-w-xs truncate py-2 text-xs text-muted">
                        {traceTurn(row) ?? "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <PaginationBar
            total={filtered.length}
            page={safePage}
            pageSize={pageSize}
            onPageChange={(p) => updateParams({ page: p > 1 ? String(p) : null })}
            onPageSizeChange={(sz) => updateParams({ size: sz === 25 ? null : String(sz) }, true)}
          />
        </div>
      )}

      <Drawer
        open={Boolean(selectedTrace)}
        onClose={() => updateParams({ trace: null })}
        title={selectedTrace ? activityTitle(selectedTrace) : "Activity"}
        subtitle={
          selectedTrace
            ? `${selectedTrace.spans?.length ?? 0} steps`
            : undefined
        }
        headerActions={
          selectedTrace ? (
            <Link
              to={`/traces/${encodeURIComponent(selectedTrace.id)}${activitySearch}`}
              className="inline-flex items-center gap-1 rounded-control border border-border bg-page px-2.5 py-1 text-xs font-medium text-accent-mid hover:bg-accent-tint"
            >
              <span>Open full page</span>
              <ExternalLink size={12} />
            </Link>
          ) : null
        }
      >
        {selectedTrace ? <TraceDetailView trace={selectedTrace} compact /> : null}
      </Drawer>
    </Page>
  );
}
