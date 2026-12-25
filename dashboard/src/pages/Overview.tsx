import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  EyeOff,
  Scale,
  type IconComponent,
} from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import {
  loadEvalsResult,
  loadHistoryResult,
  loadMetricsResult,
  loadProposalsResult,
  pct,
  type EvalRow,
  type MetricsFile,
  type ProposalRow,
} from "@/lib/api";

type KpiCard = {
  id: string;
  label: string;
  href: string;
  icon: IconComponent;
  value: string;
  sub: string | null;
  unavailable: boolean;
};

export function OverviewPage() {
  const [metrics, setMetrics] = useState<MetricsFile | null>(null);
  const [recentFails, setRecentFails] = useState<EvalRow[]>([]);
  const [history, setHistory] = useState<number[]>([]);
  const [proposals, setProposals] = useState<ProposalRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    Promise.all([
      loadMetricsResult(),
      loadEvalsResult(),
      loadHistoryResult(),
      loadProposalsResult(),
    ]).then(([mRes, evalsRes, histRes, propsRes]) => {
      setMetrics(mRes.data);
      setRecentFails(evalsRes.data.filter((e) => !e.passed).slice(0, 5));
      if (histRes.data) {
        const vals = histRes.data
          .trim()
          .split("\n")
          .map((l) => {
            try {
              const o = JSON.parse(l);
              return o.verified_task_success_rate?.value;
            } catch {
              return null;
            }
          })
          .filter((v): v is number => typeof v === "number");
        setHistory(vals);
      }
      setProposals(propsRes.data);
      const errs = [mRes.error, evalsRes.error].filter(Boolean);
      setError(errs.length > 0 ? errs.join("; ") : null);
      setLoaded(true);
    });
  }, []);

  const silentReason =
    metrics?.unavailable_reasons?.silent_failure_rate ??
    metrics?.unavailable_reason ??
    "Production outcome labels are not collected.";
  const judgeReason =
    metrics?.unavailable_reasons?.judge_calibration ??
    metrics?.unavailable_reason ??
    "Human judge ground-truth labels are not collected.";

  const cards: KpiCard[] = [
    {
      id: "verified",
      label: "Verified task success",
      href: "/evals",
      icon: CheckCircle2,
      value:
        metrics?.verified_task_success_rate != null
          ? pct(metrics.verified_task_success_rate.value)
          : "—",
      sub:
        metrics?.verified_task_success_rate != null
          ? `n = ${metrics.verified_task_success_rate.n} live runs`
          : null,
      unavailable: false,
    },
    {
      id: "role-eval",
      label: "Role eval pass rate",
      href: "/evals",
      icon: ClipboardCheck,
      value:
        metrics?.role_eval_pass_rate != null
          ? pct(metrics.role_eval_pass_rate.value)
          : "—",
      sub:
        metrics?.role_eval_pass_rate != null
          ? `n = ${metrics.role_eval_pass_rate.n} role checks`
          : null,
      unavailable: false,
    },
    {
      id: "knowledge",
      label: "Knowledge consultation",
      href: "/knowledge",
      icon: BookOpen,
      value:
        metrics?.knowledge_consultation_rate != null
          ? pct(metrics.knowledge_consultation_rate.value)
          : "—",
      sub:
        metrics?.knowledge_consultation_rate != null
          ? `${metrics.knowledge_consultation_rate.consulted ?? 0}/${metrics.knowledge_consultation_rate.n} docs used`
          : null,
      unavailable: false,
    },
    {
      id: "corr",
      label: "Eval–pass correlation",
      href: "/correlation",
      icon: Activity,
      value:
        metrics?.eval_to_prod_correlation != null &&
        Number.isFinite(metrics.eval_to_prod_correlation.value)
          ? metrics.eval_to_prod_correlation.value.toFixed(2)
          : "—",
      sub:
        metrics?.eval_to_prod_correlation != null
          ? `n = ${metrics.eval_to_prod_correlation.n}`
          : "insufficient variance",
      unavailable: false,
    },
    {
      id: "silent",
      label: "Silent failure rate",
      href: "/correlation",
      icon: EyeOff,
      value:
        metrics?.silent_failure_rate != null
          ? pct(metrics.silent_failure_rate.value)
          : "unavailable",
      sub:
        metrics?.silent_failure_rate != null
          ? `n = ${metrics.silent_failure_rate.n}`
          : silentReason,
      unavailable: metrics?.silent_failure_rate == null,
    },
    {
      id: "judge",
      label: "Judge calibration",
      href: "/correlation",
      icon: Scale,
      value:
        metrics?.judge_calibration != null
          ? pct(metrics.judge_calibration.accuracy)
          : "unavailable",
      sub:
        metrics?.judge_calibration != null
          ? `n = ${metrics.judge_calibration.n}`
          : judgeReason,
      unavailable: metrics?.judge_calibration == null,
    },
  ];

  const minHist = history.length > 0 ? Math.min(...history) : 0;
  const maxHist = history.length > 0 ? Math.max(...history) : 1;
  const visibleProposals = proposals.slice(0, 5);

  return (
    <Page
      title="Overview"
      lede="Verified outcomes from the local pipeline. Empty until you export UI data."
    >
      <ErrorBanner message={error} />

      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !metrics ? (
        <EmptyState
          title="No metrics yet"
          hint="From the repo: python -m pipeline.export_ui  then refresh."
        />
      ) : (
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
          {cards.map((card) => {
            const Icon = card.icon;
            return (
              <Link
                key={card.id}
                to={card.href}
                className="rounded-control border border-border bg-surface p-4 hover:border-border-strong"
              >
                <div className="flex items-center justify-between gap-2">
                  <p className="text-kicker text-muted">{card.label}</p>
                  <Icon size={16} className={card.unavailable ? "text-muted" : "text-accent-mid"} />
                </div>
                <p
                  className={
                    card.unavailable
                      ? "mt-2 text-base font-medium text-muted"
                      : "num mt-2 text-2xl"
                  }
                >
                  {card.value}
                </p>
                {card.sub ? <p className="mt-1 text-xs text-muted">{card.sub}</p> : null}
              </Link>
            );
          })}
        </div>
      )}

      <div className="mt-8">
        <h2 className="mb-2 text-sm font-medium">Recent eval failures</h2>
        {recentFails.length === 0 ? (
          <p className="text-sm text-muted">No failures.</p>
        ) : (
          <ul className="space-y-1 text-sm">
            {recentFails.map((e, i) => (
              <li key={`${e.agent_id}-${e.task_id}-${i}`}>
                <span className="font-medium">{e.agent_id}</span> · {e.task_id} (score{" "}
                {pct(e.score, 0)})
              </li>
            ))}
          </ul>
        )}
      </div>

      {history.length > 1 && (
        <div className="mt-8">
          <h2 className="mb-2 text-sm font-medium">Verified task success trend</h2>
          <div className="inline-flex items-center gap-3 rounded-control border border-border bg-surface px-4 py-3">
            <svg width="200" height="44" className="text-accent-mid" role="img" aria-label="Verified task success sparkline">
              <title>
                {`Verified task success across ${history.length} exports: min ${pct(minHist)}, max ${pct(maxHist)}, latest ${pct(history[history.length - 1])}`}
              </title>
              <polyline
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                points={history
                  .map((v, i) => {
                    const x = (i / (history.length - 1)) * 190 + 5;
                    const y = 38 - v * 32;
                    return `${x},${y}`;
                  })
                  .join(" ")}
              />
              {history.map((v, i) => {
                const x = (i / (history.length - 1)) * 190 + 5;
                const y = 38 - v * 32;
                return (
                  <circle key={i} cx={x} cy={y} r="2" fill="currentColor">
                    <title>{`Run #${i + 1}: ${pct(v)}`}</title>
                  </circle>
                );
              })}
            </svg>
            <div className="num flex flex-col justify-between gap-1 text-[11px] text-muted">
              <span>max {pct(maxHist)}</span>
              <span>min {pct(minHist)}</span>
            </div>
          </div>
        </div>
      )}

      <div className="mt-8">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h2 className="text-sm font-medium">Proposals ({proposals.length})</h2>
          <Link
            to="/knowledge?tab=proposals"
            className="text-xs font-medium text-accent-mid hover:underline"
          >
            View all →
          </Link>
        </div>
        {proposals.length === 0 ? (
          <p className="text-sm text-muted">No proposals.</p>
        ) : (
          <ul className="space-y-1 text-sm">
            {visibleProposals.map((p, i) => (
              <li key={`${p.id}-${i}`}>
                {p.id} · <span className="text-secondary">{p.path}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {metrics?.generated_at ? (
        <p className="mt-4 text-xs text-muted">Exported {metrics.generated_at}</p>
      ) : null}
    </Page>
  );
}
