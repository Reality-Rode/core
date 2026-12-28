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
  type JobOutcome,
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
              const metric = o.recorded_pass_rate ?? o.verified_task_success_rate;
              return metric?.n === 0 ? null : metric?.value;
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
  const outcomes = metrics?.job_outcomes;
  const recordedPass = metrics?.recorded_pass_rate ?? metrics?.verified_task_success_rate;
  const jobStatusLabel = (job: JobOutcome) =>
    job.status === "verified" ? "Verified" : job.status[0].toUpperCase() + job.status.slice(1);

  const cards: KpiCard[] = [
    {
      id: "verified",
      label: "Recorded pass rate",
      href: "/evals",
      icon: CheckCircle2,
      value:
        recordedPass != null && recordedPass.n > 0
          ? pct(recordedPass.value)
          : "unavailable",
      sub:
        recordedPass != null
          ? `n = ${recordedPass.n} recorded runs`
          : "No recorded pass data",
      unavailable: recordedPass == null || recordedPass.n === 0,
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
        metrics?.eval_to_prod_correlation != null && metrics.eval_to_prod_correlation.n > 0 && Number.isFinite(metrics.eval_to_prod_correlation.value)
          ? metrics.eval_to_prod_correlation.value.toFixed(2)
          : "—",
      sub:
        metrics?.eval_to_prod_correlation != null && metrics.eval_to_prod_correlation.n > 0
          ? `n = ${metrics.eval_to_prod_correlation.n} recorded-pass pairs`
          : "unavailable",
      unavailable: metrics?.eval_to_prod_correlation == null || metrics.eval_to_prod_correlation.n === 0,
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
      lede="Recorded policy results and independently checked task outcomes from the local pipeline."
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

      {outcomes ? (
        <section className="mt-8 rounded-control border border-border bg-surface p-4 sm:p-5" aria-labelledby="outcomes-heading">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 id="outcomes-heading" className="text-sm font-semibold">Task outcome verification</h2>
              <p className="mt-1 text-xs text-muted">Each expected job appears once. Verification requires a policy pass and an independent check.</p>
            </div>
            <span className="num rounded-full border border-border px-2.5 py-1 text-xs text-secondary">{outcomes.expected} expected jobs</span>
          </div>
          {outcomes.expected === 0 ? <p className="mt-3 text-sm text-muted">No jobs were present in the intake.</p> : <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {([
              ["Verified", outcomes.verified, "text-pass"], ["Failed", outcomes.failed, "text-fail"], ["Pending", outcomes.pending, "text-warn"],
              ["Missing", outcomes.missing, "text-muted"],
            ] as const).map(([label, value, tone]) => (
              <div key={label} className="rounded-control border border-border px-3 py-2">
                <div className={`num text-lg ${tone}`}>{value}</div><div className={`text-[11px] ${tone}`}>{label}</div>
              </div>
            ))}
          </div>
          }
          {outcomes.expected > 0 ? <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 border-t border-border pt-3 text-xs">
            <span className="text-secondary">{outcomes.label_coverage == null ? "Label coverage unavailable" : `${pct(outcomes.label_coverage)} label coverage · ${outcomes.labeled} of ${outcomes.expected}`}</span>
            <span className="text-secondary">{outcomes.correlation == null || outcomes.paired === 0 ? "Independent correlation unavailable" : `Independent correlation ${outcomes.correlation.toFixed(2)}`} · n = {outcomes.paired} pairs</span>
          </div>
          : null}
          {outcomes.invalid_rows > 0 ? <p className="mt-3 rounded-control border border-warn/40 bg-warn-tint px-3 py-2 text-xs text-warn">Warning: {outcomes.invalid_rows} invalid outcome row(s) were excluded from labeled comparisons.</p> : null}
          {outcomes.expected > 0 && outcomes.jobs.length > 0 ? (
            <details className="mt-4 border-t border-border pt-3">
              <summary className="cursor-pointer text-xs font-medium text-accent-mid">Per-job evidence ({outcomes.jobs.length})</summary>
              <div className="mt-3 space-y-2">
                {outcomes.jobs.map((job) => (
                  <article key={job.number} className="grid gap-2 rounded-control border border-border px-3 py-2 text-xs sm:grid-cols-[7rem_1fr] sm:items-start">
                    <strong>Job {job.number}: {jobStatusLabel(job)}</strong>
                    <div className="grid grid-cols-2 gap-1.5 text-secondary sm:grid-cols-4">
                      <span className="rounded-full bg-page px-2 py-1">Policy · {job.policy}</span><span className="rounded-full bg-page px-2 py-1">Declared · {job.declared}</span><span className="rounded-full bg-page px-2 py-1">Effect · {job.effect}</span><span className="rounded-full bg-page px-2 py-1">Approval · {job.approval.replaceAll("_", " ")}</span>
                      {job.reason ? <span className="basis-full pt-1 text-muted">{job.reason}</span> : null}
                    </div>
                  </article>
                ))}
              </div>
            </details>
          ) : outcomes.expected > 0 ? <p className="mt-3 text-xs text-muted">No per-job records are available.</p> : null}
        </section>
      ) : null}

      {history.length > 1 && (
        <div className="mt-8">
          <h2 className="mb-2 text-sm font-medium">Recorded pass rate trend</h2>
          <div className="inline-flex items-center gap-3 rounded-control border border-border bg-surface px-4 py-3">
            <svg width="200" height="44" className="text-accent-mid" role="img" aria-label="Recorded pass rate sparkline">
              <title>
                {`Recorded pass rate across ${history.length} exports: min ${pct(minHist)}, max ${pct(maxHist)}, latest ${pct(history[history.length - 1])}`}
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
