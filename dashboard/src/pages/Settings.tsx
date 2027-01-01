import { useEffect, useState } from "react";
import { AIConnections, useAIConnections } from "@/components/AIConnections";
import { CodexSetup, useCodexSetup } from "@/components/CodexSetup";
import { Page } from "@/components/shell";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { RecordType } from "@/components/RecordType";
import { PhoneAccess } from "@/components/PhoneAccess";
import { StateMark } from "@/components/StateMark";
import { TeamDirectories } from "@/components/TeamDirectories";
import { isAuthoringAvailable, loadAgentsResult, loadEvalsResult, loadKnowledgeResult, loadMetricsResult, loadProposalsResult, loadTracesResult } from "@/lib/api";
import { useTechnicalDetails } from "@/lib/detailPreference";

type SourceState = { label: string; available: boolean };

function localTime(value?: string): string {
  if (!value || !Number.isFinite(new Date(value).getTime())) return "Time unavailable";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function ConnectionSettings({ organization }: { organization: string }) {
  const setup = useAIConnections(organization, true);
  const [executionOpen, setExecutionOpen] = useState(() => window.location.hash === "#workflow-execution");
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id === "ai-connections" || id === "workflow-execution") {
      document.getElementById(id)?.scrollIntoView({ block: "start" });
    }
  }, []);
  return <section className="my-5 space-y-4 rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6" aria-labelledby="ai-connections">
    <h2 id="ai-connections" className="text-base font-semibold">AI connections</h2>
    <AIConnections setup={setup} />
    <details id="workflow-execution" className="scroll-mt-6" open={executionOpen}
      onToggle={event => setExecutionOpen(event.currentTarget.open)}>
      <summary className="rr-focus cursor-pointer text-sm font-semibold">Managed workflow execution</summary>
      {executionOpen && <WorkflowExecutionConnection organization={organization} busy={setup.busy} />}
    </details>
  </section>;
}

function WorkflowExecutionConnection({ organization, busy }: { organization: string; busy: boolean }) {
  const setup = useCodexSetup(organization, true);
  return <div className="mt-3"><CodexSetup setup={setup} authoringBusy={busy} showModelPicker /></div>;
}

export function SettingsPage() {
  const orgId = decodeURIComponent(window.location.pathname.split("/")[2] || "default");
  const [technicalOpen, setTechnicalOpen] = useTechnicalDetails(orgId);
  const [metricsTime, setMetricsTime] = useState<string | null>(null);
  const [refreshedAt, setRefreshedAt] = useState<string | null>(null);
  const [sources, setSources] = useState<SourceState[] | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([
      loadMetricsResult(signal), loadAgentsResult(signal), loadTracesResult(signal), loadEvalsResult(signal),
      loadKnowledgeResult(undefined, signal), loadProposalsResult(undefined, signal),
    ]).then(([metrics, agents, traces, evals, knowledge, proposals]) => {
      if (signal.aborted) return;
      setMetricsTime(!metrics.error ? metrics.data?.generated_at ?? null : null);
      setRefreshedAt(new Date().toISOString());
      setSources([
        { label: "Metrics summary", available: !metrics.error && metrics.data != null },
        { label: "Roles and rules", available: !agents.error },
        { label: "Activity history", available: !traces.error },
        { label: "Quality checks", available: !evals.error },
        { label: "Instructions and policies", available: !knowledge.error },
        { label: "Review changes", available: !proposals.error },
      ]);
      setLoading(false);
    }).catch(() => {
      if (signal.aborted) return;
      setSources(null);
      setLoading(false);
    });
    return () => controller.abort();
  }, [orgId]);
  const missing = sources?.filter((source) => !source.available) ?? [];

  return <Page title="Data and settings" lede="Choose what this view includes and understand when its data was last available.">
    <ErrorBoundary variant="panel" name="Team directories"><TeamDirectories /></ErrorBoundary>
    {isAuthoringAvailable() && <ErrorBoundary variant="panel" name="AI connections" resetKey={orgId}>
      <ConnectionSettings key={orgId} organization={orgId} />
    </ErrorBoundary>}
    {isAuthoringAvailable() && <ErrorBoundary variant="panel" name="Phone approvals"><PhoneAccess /></ErrorBoundary>}
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(17rem,.85fr)]">
      <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
        <div className="flex items-center gap-3"><RecordType kind="organization" /><span className="text-muted" aria-hidden="true">·</span><code className="num break-all text-sm text-secondary">{orgId}</code></div>
        <p className="mt-3 max-w-2xl text-sm leading-6 text-secondary">Organization selection sets the records shown in this dashboard. Switching organizations clears the current search and record selection. Preferences are saved separately for each organization.</p>
      </section>
      <section className="rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
        <RecordType kind="system" />
        <h2 className="mt-4 text-sm font-semibold">Technical detail preference</h2>
        <label className="rr-focus mt-3 flex cursor-pointer items-start gap-3 rounded-xl border border-border bg-page/70 p-3 text-sm">
          <input type="checkbox" className="mt-0.5 size-4 accent-accent" checked={technicalOpen} onChange={(event) => setTechnicalOpen(event.target.checked)} />
          <span><span className="font-medium">Keep technical details open</span><span className="mt-0.5 block text-xs leading-5 text-muted">Applies to check details for this organization.</span></span>
        </label>
      </section>
    </div>

    <section className="mt-5 rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6" aria-labelledby="freshness-heading">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div><h2 id="freshness-heading" className="text-base font-semibold">Data freshness</h2><p className="mt-1 text-sm text-secondary">A snapshot timestamp describes the exported metrics file. A refresh time only records when this page received a successful response.</p></div>
        {loading ? <StateMark state="active" label="Checking sources" /> : sources ? <StateMark state={missing.length ? "attention" : "pass"} label={missing.length ? "Some sources unavailable" : "Sources checked"} /> : <StateMark state="unknown" label="Source status unavailable" />}
      </div>
      <dl className="mt-5 grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl bg-page p-4"><dt className="text-xs font-medium text-muted">Metrics snapshot time</dt><dd className="mt-1 text-sm font-medium">{loading ? "Checking…" : metricsTime ? localTime(metricsTime) : "No successful metrics snapshot is available."}</dd></div>
        <div className="rounded-xl bg-page p-4"><dt className="text-xs font-medium text-muted">Successful response received</dt><dd className="mt-1 text-sm font-medium">{loading ? "Checking…" : refreshedAt ? localTime(refreshedAt) : "No successful refresh response."}</dd></div>
      </dl>
      <div className="mt-5"><h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Available sources</h3>
        {loading ? <p role="status" className="mt-2 text-sm text-secondary">Checking this organization’s sources…</p> : sources ? <ul className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{sources.map((source) => <li key={source.label} className="flex min-w-0 items-center justify-between gap-3 rounded-xl border border-border px-3 py-2.5"><span className="min-w-0 text-sm">{source.label}</span><StateMark state={source.available ? "active" : "neutral"} label={source.available ? "Available" : "Unavailable"} /></li>)}</ul> : <p role="status" className="mt-2 rounded-xl border border-border bg-page px-3 py-3 text-sm text-secondary">Source availability could not be checked. The dashboard can still use local exported data when it is available.</p>}
        {!loading && missing.length > 0 && <p className="mt-3 text-sm text-secondary">Some source files are missing or could not be read. The dashboard keeps each section’s unavailable state visible; it does not treat missing data as zero.</p>}
      </div>
    </section>

    <details className="mt-5 rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
      <summary className="rr-focus cursor-pointer text-sm font-semibold">Administrator data and export help</summary>
      <p className="mt-3 text-sm leading-6 text-secondary">The dashboard reads local exported JSON data. An administrator can regenerate the export with <code className="num rounded bg-page px-1.5 py-0.5">python -m pipeline.export_ui</code> after updating the organization’s source records. No remote service or billed environment is required.</p>
    </details>

    <details className="mt-4 rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6">
      <summary className="rr-focus cursor-pointer text-sm font-semibold">Record and status legend</summary>
      <div className="mt-4 grid gap-5 md:grid-cols-2"><div><h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Record types</h3><div className="flex flex-wrap gap-3"><RecordType kind="role" compact /><RecordType kind="policy" compact /><RecordType kind="workflow" compact /><RecordType kind="check" compact /><RecordType kind="cost" compact /><RecordType kind="system" compact /></div></div><div><h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Status</h3><div className="flex flex-wrap gap-2"><StateMark state="pass" /><StateMark state="fail" /><StateMark state="attention" /><StateMark state="active" /><StateMark state="wait" /><StateMark state="unknown" /><StateMark state="neutral" /></div></div></div>
    </details>
  </Page>;
}
