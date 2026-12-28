import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Cog, ShieldCheck, UserCheck, type IconComponent } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { CollapsibleSection, StatusBadge } from "@/components/ui";
import { loadAgentsResult, pct, type AgentRow } from "@/lib/api";

const CATEGORY_ORDER = ["role", "policy", "system"] as const;

const CATEGORY_LABELS: Record<string, string> = {
  role: "Roles",
  policy: "Policies",
  system: "System & Workflows",
};

const CATEGORY_ICONS: Record<string, IconComponent> = {
  role: UserCheck,
  policy: ShieldCheck,
  system: Cog,
};

type StatusFilter = "all" | "passed" | "failed" | "no-live-run";

export function AgentsPage() {
  const [rows, setRows] = useState<AgentRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");

  useEffect(() => {
    loadAgentsResult().then(({ data, error: err }) => {
      setRows(data);
      setError(err);
    });
  }, []);

  const filteredRows = useMemo(() => {
    if (!rows) return [];
    if (statusFilter === "all") return rows;
    return rows.filter((r) => (r.status ?? "no-live-run") === statusFilter);
  }, [rows, statusFilter]);

  const grouped = useMemo(() => {
    const buckets: Record<string, AgentRow[]> = {};
    for (const row of filteredRows) {
      const cat = row.category || "system";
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
      const passedCount = items.filter((i) => i.status === "passed").length;
      const failedCount = items.filter((i) => i.status === "failed").length;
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
    <Page title="Agents" lede="Grouped by category from eval runs and live turns. No mock fleet.">
      <ErrorBanner message={error} />

      <div className="mb-4 flex flex-wrap items-center gap-2">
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
            {st === "all" ? "All status" : st}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-3">
          {rows ? (
            <span className="num text-xs text-muted">
              {filteredRows.length} of {rows.length} agents
            </span>
          ) : null}
          <Link
            to="/studio?tab=roles"
            className="rounded-control border border-border bg-surface px-2.5 py-1 text-xs font-medium text-accent-mid hover:bg-accent-tint"
          >
            Author Roles →
          </Link>
        </div>
      </div>

      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No agents" hint="Run the pipeline export after evals exist." />
      ) : grouped.length === 0 ? (
        <EmptyState title="No matching agents" hint="Change the status filter above." />
      ) : (
        <div className="space-y-4">
          {grouped.map((group) => (
            <CollapsibleSection
              key={group.category}
              title={`${group.label} (${group.items.length})`}
              icon={group.icon}
              summary={
                <>
                  <StatusBadge status="passed" label={`${group.passedCount} pass`} />
                  {group.failedCount > 0 ? (
                    <StatusBadge status="failed" label={`${group.failedCount} fail`} />
                  ) : null}
                </>
              }
            >
              <div className="overflow-x-auto">
                <table className="table-mid w-full text-sm">
                  <thead className="sticky top-0 bg-surface">
                    <tr className="border-b border-border text-left text-xs text-muted">
                      <th className="py-2 pr-3 font-medium">Id</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 font-medium">Last task</th>
                      <th className="py-2 pr-3 font-medium">Recorded pass</th>
                      <th className="py-2 pr-3 font-medium">n</th>
                      <th className="py-2 font-medium">Last live run</th>
                    </tr>
                  </thead>
                  <tbody>
                    {group.items.map((row) => (
                      <tr key={row.id} className="border-b border-border last:border-b-0">
                        <td className="py-2 pr-3 font-medium">
                          <Link
                            to={`/agents/${encodeURIComponent(row.id)}`}
                            className="text-accent-mid hover:underline"
                          >
                            {row.name || row.id}
                          </Link>
                        </td>
                        <td className="py-2 pr-3">
                          <StatusBadge status={row.status ?? "no-live-run"} />
                        </td>
                        <td className="py-2 pr-3 text-secondary">{row.last_task ?? "—"}</td>
                        <td className="num py-2 pr-3">
                          {row.verified_success_rate != null
                            ? pct(row.verified_success_rate)
                            : "—"}
                        </td>
                        <td className="num py-2 pr-3">{row.n ?? "—"}</td>
                        <td className="num py-2 text-xs text-muted">
                          {row.last_run_at ?? "—"}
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
