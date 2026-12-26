import { useEffect, useState } from "react";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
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

function decisionClass(decision: string): string {
  const d = decision.toLowerCase();
  if (d === "promoted" || d === "accepted") return "bg-pass-tint text-pass";
  if (d === "rejected" || d === "failed" || d === "reverted") return "bg-fail-tint text-fail";
  return "bg-warn-tint text-warn";
}

export function ExperimentsPage() {
  const [payload, setPayload] = useState<ExperimentsPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    loadExperiments().then(({ data, error: err }) => {
      setPayload(data);
      setError(err);
      setLoaded(true);
    });
  }, []);

  const campaign = payload?.campaign ?? null;
  const hypotheses = payload?.hypotheses ?? [];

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
                <p className="mt-1 text-lg font-semibold">{campaign.status}</p>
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
            <h2 className="mb-3 text-sm font-semibold">
              Hypotheses ({hypotheses.length})
            </h2>
            {hypotheses.length === 0 ? (
              <p className="text-sm text-muted">No hypotheses recorded yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="table-wide w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-left text-muted">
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
                    {hypotheses.map((h) => (
                      <tr key={`${h.id}-${h.iteration ?? ""}-${h.ts}`} className="border-b border-border align-top">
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
                          <span
                            className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${decisionClass(h.decision)}`}
                          >
                            {h.decision || "—"}
                          </span>
                        </td>
                        <td className="num py-2 pr-3 text-xs text-secondary">
                          {formatSnapshot(h.dev_before)} → {formatSnapshot(h.dev_after)}
                        </td>
                        <td className="num py-2 pr-3 text-xs text-secondary">
                          {formatSnapshot(h.holdout)}
                        </td>
                        <td className="py-2 pr-3 text-xs text-secondary">{h.reason || "—"}</td>
                        <td className="num py-2 text-xs text-muted">{h.ts || "—"}</td>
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
