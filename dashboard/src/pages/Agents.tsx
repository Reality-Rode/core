import { useSavedNames } from "@/lib/teamScope";
import { RecordType } from "@/components/RecordType";
import { definitionName, displayName, timeLabel } from "@/lib/displayNames";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Cog, Gavel, UserRound, type IconComponent } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { CollapsibleSection, StatusBadge } from "@/components/ui";
import { loadAgentsResult, type AgentRow } from "@/lib/api";

const CATEGORY_ORDER = ["role", "policy", "system"] as const;

const CATEGORY_LABELS: Record<string, string> = {
  role: "Roles",
  policy: "Policies",
  system: "System and workflows",
};

const CATEGORY_ICONS: Record<string, IconComponent> = {
  role: UserRound,
  policy: Gavel,
  system: Cog,
};

type StatusFilter = "all" | "passed" | "failed" | "no-live-run";

export const entryName = (row:AgentRow) => row.category === "role" || row.category === "policy" ? definitionName(row.category, row.id)
  : displayName({kind:row.category ?? "system",id:row.id,title:row.display_title ?? row.name});
export const entryStatus = (row:AgentRow) => row.live_counts ? row.live_counts.total ? row.latest_live_status ?? "unknown" : "no-live-run" : row.status ?? "no-live-run";
export const entryCount = (counts?: AgentRow["live_counts"]) => counts ? counts.total ? counts.passed + " of " + counts.total : "No records" : "Unavailable";

export function AgentsPage() {
  const names = useSavedNames();
  const [query,setQuery]=useState("");
  const [rows, setRows] = useState<AgentRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    loadAgentsResult(signal).then(({ data, error: err }) => {
      if (signal.aborted) return;
      setRows(data);
      setError(err);
    });
    return () => controller.abort();
  }, []);

  const filteredRows = useMemo(() => {
    if (!rows) return [];
    return rows.filter(r=>(statusFilter==="all" || entryStatus(r)===statusFilter) &&
      (entryName(r)+" "+r.id).toLowerCase().includes(query.trim().toLowerCase()));
  }, [rows, statusFilter,query,names]);

  const grouped = useMemo(() => {
    const buckets: Record<string, AgentRow[]> = Object.create(null);
    for (const row of filteredRows) {
      const cat = row.category && Object.hasOwn(CATEGORY_LABELS,row.category) ? row.category : "system";
      if (!buckets[cat]) buckets[cat] = [];
      buckets[cat].push(row);
    }
    const keys = [
      ...CATEGORY_ORDER.filter((c) => buckets[c]?.length),
      ...Object.keys(buckets)
        .filter((c) => !CATEGORY_ORDER.includes(c as (typeof CATEGORY_ORDER)[number]))
        .sort(),
    ];
    return keys.map((cat) => {
      const items = buckets[cat].sort((a, b) => a.id.localeCompare(b.id));
      const passedCount = items.filter((i) => entryStatus(i) === "passed").length;
      const failedCount = items.filter((i) => entryStatus(i) === "failed").length;
      return {
        category: cat,
        label: CATEGORY_LABELS[cat] ?? cat,
        icon: CATEGORY_ICONS[cat] ?? Cog,
        items,
        passedCount,
        failedCount,
      };
    });
  }, [filteredRows]);

  return (
    <Page title="Roles and rules" lede="Find who handles work and which rules apply. Compare recorded runs and practice checks separately.">
      <ErrorBanner message={error} />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <input className="max-w-full rounded-control border border-border px-3 py-1.5 text-sm" placeholder="Find by name or ID" aria-label="Find by name or ID" value={query} onChange={e=>setQuery(e.target.value)}/>
        {(["all", "passed", "failed", "no-live-run"] as StatusFilter[]).map((st) => (
          <button
            key={st}
            type="button"
            onClick={() => setStatusFilter(st)}
            className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
              statusFilter === st
                ? "border-accent bg-accent-tint text-accent-mid"
                : "border-border bg-surface text-secondary hover:bg-page"
            }`}
          >
            {st === "all" ? "All results" : st==="no-live-run"?"No live runs":st}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-3">
          {rows ? (
            <span className="num text-xs text-muted">
              {filteredRows.length} of {rows.length} entries
            </span>
          ) : null}
          <Link
            to="/studio?tab=roles"
            className="rounded-control border border-border bg-surface px-2.5 py-1 text-xs font-medium text-accent-mid hover:bg-accent-tint"
          >
            Review roles →
          </Link>
        </div>
      </div>

      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No roles or rules" hint="No roles or rules were found in this snapshot." />
      ) : grouped.length === 0 ? (
        <EmptyState title="No matching entries" hint="Change the status filter above." />
      ) : (
        <div className="space-y-4">
          {grouped.map((group) => (
            <CollapsibleSection
              key={group.category}
              title={`${group.label} (${group.items.length})`}
              icon={group.icon}
              summary={
                <>
                  {group.passedCount > 0 && <StatusBadge status="passed" label={`${group.passedCount} passed`} />}
                  {group.failedCount > 0 ? (
                    <StatusBadge status="failed" label={`${group.failedCount} failed`} />
                  ) : null}
                </>
              }
            >
              <div className="overflow-x-auto">
                <table className="rr-entry-list table-mid w-full text-sm">
                  <thead className="sticky top-0 bg-surface">
                    <tr className="border-b border-border text-left text-xs text-muted">
                      <th className="py-2 pr-3 font-medium">Name</th>
                      <th className="py-2 pr-3 font-medium">Latest run</th>
                      <th className="py-2 pr-3 font-medium">Live passes</th>
                      <th className="py-2 pr-3 font-medium">Practice passes</th>
                      <th className="py-2 font-medium">Last live run</th>
                    </tr>
                  </thead>
                  <tbody>
                    {group.items.map((row) => (
                      <tr key={row.id} className="border-b border-border last:border-b-0">
                        <td className="py-2 pr-3 font-medium">
                          <Link
                            to={`/agents/${encodeURIComponent(row.id)}`}
                            className="inline-flex flex-wrap items-center gap-2 text-accent-mid hover:underline"
                          >
                            <RecordType kind={row.category ?? "system"} compact /> {entryName(row)}
                          </Link>
                        </td>
                        <td className="py-2 pr-3">
                          <StatusBadge status={entryStatus(row)} />
                        </td>
                        <td className="num py-2 pr-3">
                          <span className="font-sans text-secondary md:hidden">Live passes · </span>{entryCount(row.live_counts)}
                        </td>
                        <td className="num py-2 pr-3"><span className="font-sans text-secondary md:hidden">Practice passes · </span>{entryCount(row.practice_counts)}</td>
                        <td className={row.latest_live_at ? "num py-2 text-xs text-muted" : "hidden md:table-cell"}>
                          {row.latest_live_at ? timeLabel(row.latest_live_at) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CollapsibleSection>
          ))}
        </div>
      )}
    </Page>
  );
}
