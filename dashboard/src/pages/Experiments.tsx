import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, XCircle } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { LegendBar, PaginationBar, StatusBadge } from "@/components/ui";
import {
  loadExperiments,
  type ExperimentMetricSnapshot,
  type ExperimentsPayload,
} from "@/lib/api";

function formatSnapshot(snap: ExperimentMetricSnapshot | null | undefined): string {
  if (!snap) return "—";
  const parts: string[] = [];
  if (snap.tier1_passed != null) {
    parts.push(
      snap.tier1_total != null
        ? `T1 ${snap.tier1_passed}/${snap.tier1_total}`
        : `T1 ${snap.tier1_passed}`,
    );
  }
  if (snap.tier2_passed != null) parts.push(`T2 ${snap.tier2_passed}`);
  if (snap.tier3_passed != null) parts.push(`T3 ${snap.tier3_passed}`);
  return parts.length > 0 ? parts.join(" · ") : "—";
}

export function ExperimentsPage() {
  const [payload, setPayload] = useState<ExperimentsPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [decisionFilter, setDecisionFilter] = useState<string>("all");
  const [familyFilter, setFamilyFilter] = useState<string>("all");
  const [expandedReasons, setExpandedReasons] = useState<Record<string, boolean>>({});
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  useEffect(() => {
    loadExperiments().then(({ data, error: err }) => {
      setPayload(data);
      setError(err);
      setLoaded(true);
    });
  }, []);

  const campaign = payload?.campaign ?? null;
  const hypotheses = payload?.hypotheses ?? [];

  const decisions = useMemo(() => {
    return Array.from(
      new Set(hypotheses.map((h) => (h.decision || "unknown").toLowerCase())),
    ).sort();
  }, [hypotheses]);

  const families = useMemo(() => {
    return Array.from(
      new Set(hypotheses.map((h) => h.family || "other")),
    ).sort();
  }, [hypotheses]);

  const filtered = useMemo(() => {
    return hypotheses.filter((h) => {
      const dec = (h.decision || "unknown").toLowerCase();
      const fam = h.family || "other";
      if (decisionFilter !== "all" && dec !== decisionFilter) return false;
      if (familyFilter !== "all" && fam !== familyFilter) return false;
      return true;
    });
  }, [hypotheses, decisionFilter, familyFilter]);

  const decisionCounts = useMemo(() => {
    let promoted = 0;
    let rejected = 0;
    let other = 0;
    for (const h of hypotheses) {
      const d = (h.decision || "").toLowerCase();
      if (d === "promoted" || d === "accepted") promoted += 1;
      else if (d === "rejected" || d === "failed" || d === "reverted") rejected += 1;
      else other += 1;
    }
    return { promoted, rejected, other };
  }, [hypotheses]);

  const safePage = Math.min(page, Math.max(1, Math.ceil(filtered.length / pageSize)));
  const paged = useMemo(() => {
    const start = (safePage - 1) * pageSize;
    return filtered.slice(start, start + pageSize);
  }, [filtered, safePage, pageSize]);

  const toggleReason = (key: string) => {
    setExpandedReasons((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <Page
      title="Experiments"
      lede="Hypothesis-driven experiment campaign status and registry history."
    >
      <ErrorBanner message={error} />

      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !payload || !payload.available ? (
        <EmptyState
          title="No experiment campaign found"
          hint="Run the experiment runner and re-export UI data to populate experiments.json."
        />
      ) : (
        <div className="space-y-6">
          {campaign ? (
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              <div className="rounded-control border border-border bg-surface p-4">
                <p className="text-kicker text-muted">Campaign status</p>
                <div className="mt-1.5">
                  <StatusBadge status={campaign.status} />
                </div>
              </div>
              <div className="rounded-control border border-border bg-surface p-4">
                <p className="text-kicker text-muted">Iteration</p>
                <p className="num mt-1 text-lg">{campaign.iteration}</p>
              </div>
              <div className="rounded-control border border-border bg-surface p-4">
                <p className="text-kicker text-muted">Holdout budget</p>
                <p className="num mt-1 text-lg">
                  {campaign.holdout_queries_used} / {campaign.holdout_budget_cap}
                </p>
              </div>
              <div className="rounded-control border border-border bg-surface p-4">
                <p className="text-kicker text-muted">Consecutive no-promo</p>
                <p className="num mt-1 text-lg">{campaign.consecutive_no_promotion}</p>
              </div>
              <div className="rounded-control border border-border bg-surface p-4">
                <p className="text-kicker text-muted">Staging / PR</p>
                <p className="num mt-1 truncate text-xs text-secondary">
                  {campaign.staging_sha ? campaign.staging_sha.slice(0, 10) : "—"}
                </p>
                {campaign.pr_url ? (
                  <a
                    href={campaign.pr_url}
                    target="_blank"
                    rel="noreferrer"
                    className="mt-1 inline-block text-xs text-accent-mid hover:underline"
                  >
                    Open PR ↗
                  </a>
                ) : null}
              </div>
            </section>
          ) : null}

          <section className="rounded-control border border-border bg-surface p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">
                Hypotheses ({filtered.length} of {hypotheses.length})
              </h2>
              <LegendBar
                items={[
                  { label: "Promoted / Accepted", icon: CheckCircle2, colorVar: "var(--color-pass)", count: decisionCounts.promoted },
                  { label: "Rejected / Failed", icon: XCircle, colorVar: "var(--color-fail)", count: decisionCounts.rejected },
                  { label: "Other", icon: AlertTriangle, colorVar: "var(--color-warn)", count: decisionCounts.other },
                ]}
              />
            </div>

            {/* Decision & family facet pills */}
            {hypotheses.length > 0 ? (
              <div className="mb-4 flex flex-wrap items-center gap-3 border-b border-border pb-3 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-muted">Decision:</span>
                  {["all", ...decisions].map((dec) => (
                    <button
                      key={dec}
                      type="button"
                      onClick={() => {
                        setDecisionFilter(dec);
                        setPage(1);
                      }}
                      className={`rounded-full border px-2.5 py-0.5 font-medium transition ${
                        decisionFilter === dec
                          ? "border-accent bg-accent-tint text-accent-mid"
                          : "border-border bg-page text-secondary hover:bg-surface"
                      }`}
                    >
                      {dec === "all" ? "All" : dec}
                    </button>
                  ))}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-muted">Family:</span>
                  {["all", ...families].map((fam) => (
                    <button
                      key={fam}
                      type="button"
                      onClick={() => {
                        setFamilyFilter(fam);
                        setPage(1);
                      }}
                      className={`rounded-full border px-2.5 py-0.5 font-medium transition ${
                        familyFilter === fam
                          ? "border-accent bg-accent-tint text-accent-mid"
                          : "border-border bg-page text-secondary hover:bg-surface"
                      }`}
                    >
                      {fam === "all" ? "All" : fam}
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {hypotheses.length === 0 ? (
              <p className="text-sm text-muted">No hypotheses recorded yet.</p>
            ) : filtered.length === 0 ? (
              <p className="text-sm text-muted">No hypotheses match the selected filters.</p>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="table-wide w-full text-sm">
                    <thead className="sticky top-0 bg-surface">
                      <tr className="border-b border-border text-left text-xs text-muted">
                        <th className="py-2 pr-3 font-medium">Iter</th>
                        <th className="py-2 pr-3 font-medium">Family</th>
                        <th className="py-2 pr-3 font-medium">Hypothesis</th>
                        <th className="py-2 pr-3 font-medium">Decision</th>
                        <th className="py-2 pr-3 font-medium">Dev before → after</th>
                        <th className="py-2 pr-3 font-medium">Holdout</th>
                        <th className="py-2 pr-3 font-medium">Reason</th>
                        <th className="py-2 font-medium">Recorded</th>
                      </tr>
                    </thead>
                    <tbody>
                      {paged.map((h) => {
                        const rowKey = `${h.id}-${h.iteration ?? ""}-${h.ts}`;
                        const isExpanded = Boolean(expandedReasons[rowKey]);
                        return (
                          <tr key={rowKey} className="border-b border-border align-top last:border-b-0">
                            <td className="num py-2 pr-3">{h.iteration ?? "—"}</td>
                            <td className="num py-2 pr-3 font-medium">{h.family || "—"}</td>
                            <td className="py-2 pr-3">
                              <div className="font-medium">{h.title || h.id}</div>
                              <div className="num text-xs text-muted">
                                {h.id}
                                {h.branch ? ` · ${h.branch}` : ""}
                                {h.pr_url ? (
                                  <>
                                    {" · "}
                                    <a
                                      href={h.pr_url}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="text-accent-mid hover:underline"
                                    >
                                      PR ↗
                                    </a>
                                  </>
                                ) : null}
                              </div>
                            </td>
                            <td className="py-2 pr-3">
                              <StatusBadge status={h.decision || "unknown"} />
                            </td>
                            <td className="num py-2 pr-3 text-xs text-secondary">
                              {formatSnapshot(h.dev_before)} → {formatSnapshot(h.dev_after)}
                            </td>
                            <td className="num py-2 pr-3 text-xs text-secondary">
                              {formatSnapshot(h.holdout)}
                            </td>
                            <td className="max-w-xs py-2 pr-3 text-xs text-secondary">
                              {h.reason ? (
                                <button
                                  type="button"
                                  onClick={() => toggleReason(rowKey)}
                                  title={isExpanded ? "Click to collapse" : "Click to expand"}
                                  className="text-left hover:text-fg"
                                >
                                  <span className={isExpanded ? "whitespace-pre-wrap" : "line-clamp-2"}>
                                    {h.reason}
                                  </span>
                                </button>
                              ) : (
                                "—"
                              )}
                            </td>
                            <td className="num py-2 text-xs text-muted">{h.ts || "—"}</td>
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
                  onPageChange={setPage}
                  onPageSizeChange={(sz) => {
                    setPageSize(sz);
                    setPage(1);
                  }}
                />
              </>
            )}
          </section>
        </div>
      )}
    </Page>
  );
}
