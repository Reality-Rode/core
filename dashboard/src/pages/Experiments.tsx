import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, XCircle } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { LegendBar, PaginationBar, StatusBadge } from "@/components/ui";
import { RecordType, typeClass } from "@/components/RecordType";
import { displayName, timeLabel } from "@/lib/displayNames";
import {
  loadExperiments,
  type ExperimentMetricSnapshot,
  type ExperimentsPayload,
} from "@/lib/api";

function formatSnapshot(snap: ExperimentMetricSnapshot | null | undefined): string {
  if (!snap) return "No results reported";
  const parts: string[] = [];
  if (snap.tier1_passed != null) parts.push(snap.tier1_total != null ? `Tier 1: ${snap.tier1_passed} of ${snap.tier1_total} passed` : `Tier 1: ${snap.tier1_passed} passed · total unavailable`);
  if (snap.tier2_passed != null) parts.push(`Tier 2: ${snap.tier2_passed} passed · total unavailable`);
  if (snap.tier3_passed != null) parts.push(`Tier 3: ${snap.tier3_passed} passed · total unavailable`);
  return parts.length > 0 ? parts.join("\n") : "No results reported";
}

function decisionLabel(value: string): string {
  const key = value.toLowerCase();
  if (key === "execution_failed" || key === "failed" || key === "failure") return "Execution failed";
  if (key === "rejected") return "Rejected proposal";
  if (key === "promoted") return "Promoted";
  if (key === "accepted") return "Accepted";
  if (key === "reverted") return "Reverted";
  if (key === "unknown" || !key) return "Decision not reported";
  return value;
}

function decisionState(value: string): string {
  const key = value.toLowerCase();
  if (key === "execution_failed" || key === "failed" || key === "failure" || key === "rejected" || key === "reverted") return "failed";
  if (key === "promoted" || key === "accepted") return key;
  return key || "unknown";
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
    const controller = new AbortController();
    const { signal } = controller;
    loadExperiments(signal).then(({ data, error: err }) => {
      if (signal.aborted) return;
      setPayload(data);
      setError(err);
      setLoaded(true);
    });
    return () => controller.abort();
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
    let failed = 0;
    let reverted = 0;
    let other = 0;
    for (const h of filtered) {
      const d = (h.decision || "").toLowerCase();
      if (d === "promoted" || d === "accepted") promoted += 1;
      else if (d === "rejected") rejected += 1;
      else if (d === "failed" || d === "failure" || d === "execution_failed") failed += 1;
      else if (d === "reverted") reverted += 1;
      else other += 1;
    }
    return { promoted, rejected, failed, reverted, other };
  }, [filtered]);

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
      title="Changes tested"
      lede="See what each experiment proposed, how it was decided, and which test results were reported."
    >
      <ErrorBanner message={error} />
      {payload?.review_trials?.length ? <section className="mb-6 space-y-3">
        <h2 className="text-lg font-semibold">Instruction comparisons</h2>
        <p className="text-sm text-secondary">First attempts on matched tasks. Confirmation requires independent cases. A confirmed comparison still needs owner approval.</p>
        {payload.review_trials.map(trial => <article key={trial.id} className="rounded-control border border-border bg-surface p-4">
          <h3 className="font-semibold">Trial {trial.id} · {trial.stage === "dev" ? "Development" : "Holdout"} · {trial.decision}</h3>
          {trial.baseline && trial.candidate && <>
            <p className="my-2 text-sm">{trial.pairs} pairs · {trial.wins} wins · {trial.losses} losses · {trial.ties} ties</p>
            <div className="grid gap-4 md:grid-cols-2">{(["baseline", "candidate"] as const).map(arm => {
              const r = trial[arm]!;
              return <div key={arm} className="min-w-0 text-sm">
                <strong>{arm === "baseline" ? "Baseline" : "Candidate"}</strong> · {r.passed} first passes · {r.eventual} eventual approvals
                <p>{r.high_misses} high misses · {r.false_returns} unnecessary returns · {r.retries} retries</p>
                <p>{r.tokens.toLocaleString()} tokens · {(r.milliseconds / 1000).toFixed(1)} s · {r.cost_usd == null ? "Price unavailable" : "$" + r.cost_usd.toFixed(4)}</p>
                <code className="block break-all text-xs text-secondary">{r.revision}</code>
              </div>;
            })}</div>
          </>}
        </article>)}
      </section> : null}

      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !payload || !payload.available ? (
        <EmptyState
          title="No injection campaign found"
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
                <p className="text-kicker text-muted">Staged proposal</p>
                <p className="mt-1 text-sm text-secondary">Staging is separate from promotion and release approval.</p>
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
                  { label: "Rejected proposal", icon: XCircle, colorVar: "var(--color-fail)", count: decisionCounts.rejected },
                  { label: "Execution failed", icon: XCircle, colorVar: "var(--color-fail)", count: decisionCounts.failed },
                  { label: "Reverted", icon: AlertTriangle, colorVar: "var(--color-warn)", count: decisionCounts.reverted },
                  { label: "Other or not reported", icon: AlertTriangle, colorVar: "var(--color-secondary)", count: decisionCounts.other },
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
                  {dec === "all" ? "All" : decisionLabel(dec)}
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
                        const status = decisionState(h.decision || "unknown");
                        const title = displayName({ kind: "experiment", title: h.title, id: h.id, ordinal: h.iteration ?? undefined });
                        return (
                          <tr key={rowKey} className={`${typeClass("experiment")} border-b border-border border-l-4 border-l-[var(--rr-edge)] align-top last:border-b-0`}>
                            <td className="num py-2 pr-3">{h.iteration ?? "—"}</td>
                            <td className="py-2 pr-3"><RecordType kind="experiment" compact /><span className="sr-only">{h.family || "Family unavailable"}</span></td>
                            <td className="py-2 pr-3">
                              <div className="break-words font-medium">{title}</div>
                              <div className="mt-1 text-xs text-secondary">{decisionLabel(h.decision || "unknown")}</div>
                              {h.reason ? <p className="mt-1 max-w-sm text-xs leading-5 text-secondary">{h.reason}</p> : <p className="mt-1 text-xs text-muted">Decision reason unavailable.</p>}
                              <details className="mt-2"><summary className="cursor-pointer text-xs font-medium text-muted">Technical details</summary><dl className="mt-2 grid gap-1 text-xs"><dt className="text-muted">Reference</dt><dd className="num break-all">{h.id}</dd><dt className="mt-1 text-muted">Branch</dt><dd className="num break-all">{h.branch || "Not reported"}</dd>{h.pr_url && <><dt className="mt-1 text-muted">Pull request</dt><dd><a href={h.pr_url} target="_blank" rel="noreferrer" className="text-accent-mid underline">Open pull request</a></dd></>}</dl></details>
                            </td>
                            <td className="py-2 pr-3">
                              <StatusBadge status={status} label={decisionLabel(h.decision || "unknown")} />
                            </td>
                            <td className="py-2 pr-3 text-xs text-secondary">
                              <div><span className="font-medium">Before</span><p className="mt-1 whitespace-pre-wrap">{formatSnapshot(h.dev_before)}</p></div><div className="mt-2"><span className="font-medium">After</span><p className="mt-1 whitespace-pre-wrap">{formatSnapshot(h.dev_after)}</p></div>
                            </td>
                            <td className="py-2 pr-3 text-xs text-secondary">
                              <RecordType kind="check" compact /><p className="mt-1 whitespace-pre-wrap">{h.holdout ? formatSnapshot(h.holdout) : "Reserved test results were not reported."}</p>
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
                            <td className="py-2 text-xs text-muted">{timeLabel(h.ts)}</td>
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
