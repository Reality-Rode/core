import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { loadAgentsResult, pct, type AgentRow } from "@/lib/api";

const CATEGORY_ORDER = ["role", "policy", "system"] as const;

const CATEGORY_LABELS: Record<string, string> = {
  role: "Roles",
  policy: "Policies",
  system: "System & Workflows",
};

function statusBadgeClass(status: string | undefined): string {
  if (status === "passed") return "bg-pass-tint text-pass";
  if (status === "failed") return "bg-fail-tint text-fail";
  return "bg-page text-muted border border-border";
}

export function AgentsPage() {
  const [rows, setRows] = useState<AgentRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadAgentsResult().then(({ data, error: err }) => {
      setRows(data);
      setError(err);
    });
  }, []);

  const grouped = useMemo(() => {
    if (!rows) return [];
    const buckets: Record<string, AgentRow[]> = {};
    for (const row of rows) {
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
    return keys.map((cat) => ({
      category: cat,
      label: CATEGORY_LABELS[cat] ?? cat,
      items: buckets[cat].sort((a, b) => a.id.localeCompare(b.id)),
    }));
  }, [rows]);

  return (
    <Page title="Agents" lede="Grouped by category from eval runs and live turns. No mock fleet.">
      <ErrorBanner message={error} />

      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No agents" hint="Run the pipeline export after evals exist." />
      ) : (
        <div className="space-y-8">
          {grouped.map((group) => (
            <section key={group.category}>
              <h2 className="mb-3 text-sm font-semibold text-secondary">
                {group.label} ({group.items.length})
              </h2>
              <div className="overflow-x-auto">
                <table className="table-mid w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-left text-muted">
                      <th className="py-2 pr-3 font-medium">Id</th>
                      <th className="py-2 pr-3 font-medium">Status</th>
                      <th className="py-2 pr-3 font-medium">Last task</th>
                      <th className="py-2 pr-3 font-medium">Verified</th>
                      <th className="py-2 pr-3 font-medium">n</th>
                      <th className="py-2 font-medium">Last live run</th>
                    </tr>
                  </thead>
                  <tbody>
                    {group.items.map((row) => (
                      <tr key={row.id} className="border-b border-border">
                        <td className="py-2 pr-3 font-medium">
                          <Link
                            to={`/agents/${encodeURIComponent(row.id)}`}
                            className="text-accent-mid hover:underline"
                          >
                            {row.name || row.id}
                          </Link>
                        </td>
                        <td className="py-2 pr-3">
                          <span
                            className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${statusBadgeClass(row.status)}`}
                          >
                            {row.status ?? "no-live-run"}
                          </span>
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
            </section>
          ))}
        </div>
      )}
    </Page>
  );
}
