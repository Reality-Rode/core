import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { EmptyState, Page } from "@/components/shell";
import { loadMetrics, loadEvals, loadHistory, loadProposals, pct, type MetricsFile, type EvalRow } from "@/lib/api";

export function OverviewPage() {
  const [metrics, setMetrics] = useState<MetricsFile | null>(null);
  const [recentFails, setRecentFails] = useState<EvalRow[]>([]);
  const [history, setHistory] = useState<number[]>([]);
  const [proposals, setProposals] = useState<any[]>([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    Promise.all([loadMetrics(), loadEvals(), loadHistory(), loadProposals()]).then(([m, evals, histText, props]) => {
      setMetrics(m);
      setRecentFails(evals.filter((e) => !e.passed).slice(0, 5));
      if (histText) {
        const vals = histText.trim().split("\n").map(l => { try { const o=JSON.parse(l); return o.verified_task_success_rate?.value; } catch {return null} }).filter((v):v is number => v!=null);
        setHistory(vals);
      }
      setProposals(props);
      setLoaded(true);
    });
  }, []);

  const cards = [
    {
      id: "verified",
      label: "Verified success",
      href: "/evals",
      value: metrics?.verified_task_success_rate
        ? pct(metrics.verified_task_success_rate.value)
        : null,
      n: metrics?.verified_task_success_rate?.n,
    },
    {
      id: "silent",
      label: "Silent failure",
      href: "/correlation",
      value: metrics?.silent_failure_rate ? pct(metrics.silent_failure_rate.value) : null,
      n: metrics?.silent_failure_rate?.n,
    },
    {
      id: "catch",
      label: "Retrospective catch",
      href: "/correlation",
      value: metrics?.retrospective_catch_rate
        ? pct(metrics.retrospective_catch_rate.value)
        : null,
      n: metrics?.retrospective_catch_rate?.n,
    },
    {
      id: "corr",
      label: "Eval–prod correlation",
      href: "/correlation",
      value:
        metrics?.eval_to_prod_correlation && Number.isFinite(metrics.eval_to_prod_correlation.value)
          ? metrics.eval_to_prod_correlation.value.toFixed(2)
          : null,
      n: metrics?.eval_to_prod_correlation?.n,
    },
  ];

  return (
    <Page
      title="Overview"
      lede="Verified outcomes from the local pipeline. Empty until you export UI data."
    >
      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !metrics ? (
        <EmptyState
          title="No metrics yet"
          hint="From the repo: python -m pipeline.export_ui  then refresh."
        />
      ) : (
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          {cards.map((card) => (
            <Link
              key={card.id}
              to={card.href}
              className="rounded-control border border-border bg-surface p-4"
            >
              <p className="text-kicker text-muted">{card.label}</p>
              <p className="num mt-2 text-2xl">{card.value ?? "—"}</p>
              {card.n != null ? <p className="mt-1 text-xs text-muted">n = {card.n}</p> : null}
            </Link>
          ))}
        </div>
      )}

      <div className="mt-8">
        <h2 className="text-sm font-medium mb-2">Recent eval failures</h2>
        {recentFails.length === 0 ? (
          <p className="text-sm text-muted">No failures.</p>
        ) : (
          <ul className="text-sm space-y-1">
            {recentFails.map((e, i) => (
              <li key={i}>{e.task_id} (score {pct(e.score, 0)})</li>
            ))}
          </ul>
        )}
      </div>

      {history.length > 1 && (
        <div className="mt-8">
          <h2 className="text-sm font-medium mb-2">Trend</h2>
          <svg width="200" height="40" className="text-accent-mid">
            <polyline
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              points={history
                .map((v, i) => {
                  const x = (i / (history.length - 1)) * 190 + 5;
                  const y = 35 - (v * 30);
                  return `${x},${y}`;
                })
                .join(' ')}
            />
            {history.map((v, i) => {
              const x = (i / (history.length - 1)) * 190 + 5;
              const y = 35 - (v * 30);
              return <circle key={i} cx={x} cy={y} r="1.5" fill="currentColor" />;
            })}
          </svg>
        </div>
      )}

      <div className="mt-8">
        <h2 className="text-sm font-medium mb-2">Proposals</h2>
        {proposals.length === 0 ? (
          <p className="text-sm text-muted">No proposals.</p>
        ) : (
          <ul className="text-sm space-y-1">
            {proposals.map((p, i) => <li key={i}>{p.id} · {p.path}</li>)}
          </ul>
        )}
      </div>

      {metrics?.generated_at ? (
        <p className="mt-4 text-xs text-muted">Exported {metrics.generated_at}</p>
      ) : null}
    </Page>
  );
}
