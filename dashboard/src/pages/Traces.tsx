import { Fragment, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ExternalLink, Search } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import {
  Drawer,
  PaginationBar,
  StatusBadge,
  traceSessionGroup,
} from "@/components/ui";
import { TraceDetailView } from "@/pages/TraceInspector";
import { loadTracesResult, type TraceRow } from "@/lib/api";

type StatusFilter = "all" | "pass" | "fail" | "unknown";
type GroupBy = "none" | "session" | "agent";

function parseStatus(val: string | null): StatusFilter {
  if (val === "pass" || val === "fail" || val === "unknown") return val;
  return "all";
}

function parseGroup(val: string | null): GroupBy {
  if (val === "session" || val === "agent") return val;
  return "none";
}

function parseSize(val: string | null): number {
  const n = Number(val);
  if (n === 25 || n === 50 || n === 100) return n;
  return 25;
}

function parsePage(val: string | null): number {
  const n = Number(val);
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 1;
}

function traceStatus(row: TraceRow): "passed" | "failed" | "unknown" {
  if (row.passed === true) return "passed";
  if (row.passed === false) return "failed";
  return "unknown";
}

export function TracesPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [rows, setRows] = useState<TraceRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const query = searchParams.get("q") ?? "";
  const agentFilter = searchParams.get("agent") ?? "all";
  const statusFilter = parseStatus(searchParams.get("status"));
  const groupBy = parseGroup(searchParams.get("group"));
  const pageSize = parseSize(searchParams.get("size"));
  const page = parsePage(searchParams.get("page"));
  const selectedTraceId = searchParams.get("trace");

  useEffect(() => {
    loadTracesResult().then(({ data, error: err }) => {
      setRows(data);
      setError(err);
    });
  }, []);

  const updateParams = (updates: Record<string, string | null>, resetPage = false) => {
    const next = new URLSearchParams(searchParams);
    for (const [k, v] of Object.entries(updates)) {
      if (v == null || v === "" || ((k === "agent" || k === "status") && v === "all") || (k === "group" && v === "none")) {
        next.delete(k);
      } else {
        next.set(k, v);
      }
    }
    if (resetPage) next.delete("page");
    setSearchParams(next);
  };

  const agents = useMemo(() => {
    if (!rows) return [];
    return Array.from(new Set(rows.map((r) => r.agent_id).filter((a): a is string => Boolean(a)))).sort();
  }, [rows]);

  const filtered = useMemo(() => {
    if (!rows) return [];
    const q = query.trim().toLowerCase();
    const list = rows.filter((row) => {
      if (agentFilter !== "all" && row.agent_id !== agentFilter) return false;
      if (statusFilter === "pass" && row.passed !== true) return false;
      if (statusFilter === "fail" && row.passed !== false) return false;
      if (statusFilter === "unknown" && row.passed != null) return false;
      if (q) {
        const hay = `${row.id} ${row.name ?? ""} ${row.agent_id ?? ""} ${row.task_id ?? ""} ${row.reason ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    if (groupBy === "session") {
      return [...list].sort((a, b) =>
        traceSessionGroup(a.id).localeCompare(traceSessionGroup(b.id)) || a.id.localeCompare(b.id),
      );
    }
    if (groupBy === "agent") {
      return [...list].sort((a, b) =>
        (a.agent_id ?? "unassigned").localeCompare(b.agent_id ?? "unassigned") || a.id.localeCompare(b.id),
      );
    }
    return list;
  }, [rows, query, agentFilter, statusFilter, groupBy]);

  const groupTotals = useMemo(() => {
    const map = new Map<string, number>();
    if (groupBy === "none") return map;
    for (const r of filtered) {
      const key = groupBy === "session" ? traceSessionGroup(r.id) : (r.agent_id ?? "unassigned");
      map.set(key, (map.get(key) ?? 0) + 1);
    }
    return map;
  }, [filtered, groupBy]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pageRows = useMemo(() => {
    const start = (safePage - 1) * pageSize;
    return filtered.slice(start, start + pageSize);
  }, [filtered, safePage, pageSize]);

  const selectedTrace = useMemo(() => {
    if (!selectedTraceId || !rows) return null;
    return rows.find((r) => r.id === selectedTraceId) ?? null;
  }, [rows, selectedTraceId]);

  const handleOpenTrace = (trace: TraceRow) => {
    const isDesktop = typeof window !== "undefined" && window.matchMedia("(min-width: 1024px)").matches;
    if (isDesktop) {
      updateParams({ trace: trace.id });
    } else {
      navigate(`/traces/${encodeURIComponent(trace.id)}`);
    }
  };

  const hasActiveFilters = Boolean(query || agentFilter !== "all" || statusFilter !== "all" || groupBy !== "none");

  return (
    <Page title="Traces" lede="Role-injection and live-run spans exported from the pipeline.">
      <ErrorBanner message={error} />

      <div className="sticky top-14 z-10 mb-4 flex flex-wrap items-center gap-2 rounded-control border border-border bg-surface/95 p-3 backdrop-blur-sm">
        <div className="relative min-w-48 flex-1">
          <Search size={14} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-muted" />
          <input
            type="text"
            value={query}
            onChange={(e) => updateParams({ q: e.target.value }, true)}
            placeholder="Search trace ID, name, agent, task…"
            className="w-full rounded-control border border-border bg-page py-1.5 pr-3 pl-8 text-sm"
          />
        </div>

        <select
          aria-label="Filter by agent"
          value={agentFilter}
          onChange={(e) => updateParams({ agent: e.target.value }, true)}
          className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs"
        >
          <option value="all">All agents</option>
          {agents.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => updateParams({ status: e.target.value }, true)}
          className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs"
        >
          <option value="all">All status</option>
          <option value="pass">Pass</option>
          <option value="fail">Fail</option>
          <option value="unknown">Unknown</option>
        </select>

        <select
          aria-label="Group traces by"
          value={groupBy}
          onChange={(e) => updateParams({ group: e.target.value }, true)}
          className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs"
        >
          <option value="none">Group: None</option>
          <option value="session">Group: Session</option>
          <option value="agent">Group: Agent</option>
        </select>

        {hasActiveFilters ? (
          <button
            type="button"
            onClick={() => updateParams({ q: null, agent: null, status: null, group: null }, true)}
            className="rounded-control border border-border bg-surface px-2.5 py-1.5 text-xs text-secondary hover:bg-page"
          >
            Reset
          </button>
        ) : null}

        <span className="num ml-auto text-xs text-muted">
          {filtered.length} trace{filtered.length === 1 ? "" : "s"}
        </span>
      </div>

      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState
          title="No traces"
          hint="Record a role turn or run python -B -m pipeline.export_ui to populate traces.json."
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          title="No matching traces"
          hint="Adjust search or facet filters to see traces."
        />
      ) : (
        <div className="rounded-control border border-border bg-surface p-4">
          <div className="overflow-x-auto">
            <table className="table-mid w-full text-sm">
              <thead className="sticky top-0 bg-surface">
                <tr className="border-b border-border text-left text-xs text-muted">
                  <th className="py-2 pr-3 font-medium">Trace</th>
                  <th className="py-2 pr-3 font-medium">Agent</th>
                  <th className="py-2 pr-3 font-medium">Status</th>
                  <th className="py-2 pr-3 font-medium">Spans</th>
                  <th className="py-2 font-medium">Task</th>
                </tr>
              </thead>
              <tbody>
                {pageRows.map((row, idx) => {
                  const curGroup =
                    groupBy === "session"
                      ? traceSessionGroup(row.id)
                      : groupBy === "agent"
                        ? (row.agent_id ?? "unassigned")
                        : null;
                  const prevRow = idx > 0 ? pageRows[idx - 1] : null;
                  const prevGroup =
                    prevRow && groupBy === "session"
                      ? traceSessionGroup(prevRow.id)
                      : prevRow && groupBy === "agent"
                        ? (prevRow.agent_id ?? "unassigned")
                        : null;
                  const showGroupHeader = curGroup !== null && curGroup !== prevGroup;
                  const isSelected = selectedTraceId === row.id;
                  return (
                    <Fragment key={row.id}>
                      {showGroupHeader ? (
                        <tr className="border-b border-border bg-page">
                          <td colSpan={5} className="px-2 py-1.5 text-xs font-semibold text-secondary">
                            {curGroup}{" "}
                            <span className="num font-normal text-muted">
                              ({groupTotals.get(curGroup) ?? 0})
                            </span>
                          </td>
                        </tr>
                      ) : null}
                      <tr
                        onClick={() => handleOpenTrace(row)}
                        className={`cursor-pointer border-b border-border transition hover:bg-page ${
                          isSelected ? "bg-accent-tint/50" : ""
                        }`}
                      >
                        <td className="py-2 pr-3">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleOpenTrace(row);
                            }}
                            className="text-left font-medium text-accent-mid hover:underline"
                          >
                            {row.name || row.id}
                          </button>
                          {row.name && row.name !== row.id ? (
                            <div className="font-mono text-[11px] text-muted">{row.id}</div>
                          ) : null}
                        </td>
                        <td className="py-2 pr-3 text-xs text-secondary">{row.agent_id ?? "—"}</td>
                        <td className="py-2 pr-3">
                          <StatusBadge status={traceStatus(row)} />
                        </td>
                        <td className="num py-2 pr-3 text-xs text-secondary">
                          {row.spans?.length ?? 0}
                        </td>
                        <td className="max-w-xs truncate py-2 text-xs text-muted">
                          {row.task_id ?? "—"}
                        </td>
                      </tr>
                    </Fragment>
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
        title={selectedTrace?.name || selectedTrace?.id || "Trace"}
        subtitle={selectedTrace ? `${selectedTrace.spans?.length ?? 0} span events` : undefined}
        headerActions={
          selectedTrace ? (
            <Link
              to={`/traces/${encodeURIComponent(selectedTrace.id)}`}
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
