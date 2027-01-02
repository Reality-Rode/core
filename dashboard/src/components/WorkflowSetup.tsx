import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorBanner } from "@/components/shell";
import { studioRequest, StudioRequestError, type WorkflowCandidate } from "@/components/CodexSetup";
import { WorkflowDocuments } from "@/components/WorkflowDocuments";
import type { WorkflowCatalogRow } from "@/lib/api";
import type { SectionEdits } from "@/lib/studioDrafts";
import { displayName, type TeamFlow, type TeamGroup, type TeamMap } from "@/lib/teamMap";
import { canStartWorkflowPreview, plannerSelection, requestWorkflowPreview, workflowPlannerError, type WorkflowPreview } from "@/lib/workflowPlanner";

const controlClass = "rounded-control border border-border bg-page px-2.5 py-1.5 text-xs";

export const workflowSettings = {
  communication: "communication:\n  default: deny\n  edges: []",
  budgets: "budgets:\n  max_corrective_retries_per_edge: 2\n  max_rejection_events: 6\n  max_transport_retries: 2",
};

type Section = keyof typeof workflowSettings;

// The section editor operates on standalone frontmatter keys. Keeping byte ranges
// avoids reserializing unrelated fields, comments, anchors, and the Markdown body.
export function locateWorkflowSection(markdown: string, section: Section) {
  const frontmatter = /^---[ \t]*\r?\n([\s\S]*?)^---[ \t]*(?=\r?$)/m.exec(markdown);
  if (!frontmatter || frontmatter.index !== 0) return null;
  const content = frontmatter[1];
  if (!/^schema_version:[ \t]+2[ \t]*(?:#.*)?\r?$/m.test(content)) return null;

  // An indentless YAML sequence belongs to the preceding field.
  // Standalone comments and blank lines between keys stay outside the slice.
  const keys = [...content.matchAll(/^(?:[^\s#-]|-(?![ \t]))[^\r\n]*/gm)];
  const index = keys.findIndex((key) => key[0].startsWith(`${section}:`));
  if (index < 0) return null;

  const start = keys[index].index;
  const end = keys[index + 1]?.index ?? content.length;
  const source = content.slice(start, end).replace(/(?:\r?\n[ \t]*(?:#.*)?)+\r?\n?$/, "");
  const offset = frontmatter[0].indexOf("\n") + 1;
  return { source, start: offset + start, end: offset + start + source.length };
}

const sectionText = (source: string) => source.replaceAll("\r\n", "\n");

/** Section text that still applies to this Markdown. The rest was applied or replaced by a later edit. */
export function pendingSections(markdown: string, edits: SectionEdits): SectionEdits {
  return Object.fromEntries(Object.entries(edits).filter(([section, edit]) => {
    const range = locateWorkflowSection(markdown, section as Section);
    return range && sectionText(range.source) === edit.source;
  }));
}

const sectionDetails = {
  communication: {
    title: "Communication channels",
    help: "Each edge grants one direction. Reference step IDs and specify message kinds, maximum rounds, and maximum body bytes.",
  },
  budgets: {
    title: "Retry limits",
    help: "Set non-negative integers for corrective retries per edge, total rejections, and transport retries.",
  },
};

function SectionEditor({
  section,
  source,
  value,
  disabled,
  onChange,
  onApply,
}: {
  section: Section;
  source: string;
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
  onApply: (source: string) => void;
}) {
  const detail = sectionDetails[section];
  const validSection =
    value.startsWith(`${section}:`) &&
    value.split(/\r?\n/).slice(1).every((line) => /^\s|^#|^$/.test(line));

  return (
    <div className="space-y-1.5">
      <label className="flex flex-col gap-1 text-xs">
        <span className="font-medium text-secondary">{detail.title}</span>
        <span className="text-muted">{detail.help}</span>
        <textarea
          rows={section === "communication" ? 6 : 4}
          value={value}
          disabled={disabled}
          onChange={(event) => onChange(event.target.value)}
          className="rounded-control border border-border bg-page p-2 font-mono text-xs"
        />
      </label>
      <button
        type="button"
        disabled={disabled || value === source || !validSection}
        onClick={() => onApply(value.trimEnd())}
        className={`${controlClass} font-medium hover:bg-surface disabled:opacity-50`}
      >
        Apply to Markdown
      </button>
      {!validSection && <p className="text-xs text-warn">Keep the section key and indent its fields.</p>}
    </div>
  );
}

export function WorkflowFields({
  markdown,
  edits,
  disabled,
  onEdit,
  onChange,
}: {
  markdown: string;
  // Text typed here but not yet applied to the Markdown, by section.
  edits: SectionEdits;
  disabled: boolean;
  onEdit: (edits: SectionEdits) => void;
  onChange: (markdown: string) => void;
}) {
  const sections = (Object.keys(sectionDetails) as Section[]).flatMap((section) => {
    const range = locateWorkflowSection(markdown, section);
    return range ? [{ section, ...range }] : [];
  });
  if (!sections.length) return null;
  const edit = (section: Section, source: string, text: string) => {
    const { [section]: _, ...rest } = edits;
    onEdit(text === source ? rest : { ...rest, [section]: { source, text } });
  };

  return (
    <div className="space-y-3 rounded-control border border-border bg-surface-subtle p-3">
      {sections.map(({ section, start, end, source }) => (
        <SectionEditor
          key={`${section}:${source}`}
          section={section}
          source={sectionText(source)}
          value={edits[section]?.text ?? sectionText(source)}
          disabled={disabled}
          onChange={(value) => edit(section, sectionText(source), value)}
          onApply={(next) => {
            const replacement = source.includes("\r\n") ? next.replaceAll("\n", "\r\n") : next;
            onChange(markdown.slice(0, start) + replacement + markdown.slice(end));
          }}
        />
      ))}
    </div>
  );
}

type StartedRun = { run_id: string; active_step_id: string; status: string; team_id?: string | null };

type DemoEvent =
  | { kind: "accepted"; step_id: string; attempt: number; submission_id: string }
  | { kind: "question" | "answer"; from_step_id: string; to_step_id: string; body: string; correlation_id: string }
  | { kind: "rejected"; step_id: string; target_step_id: string; submission_id: string }
  | { kind: "retry"; step_id: string; attempt: number }
  | { kind: "completed" };

function demoEventText(event: DemoEvent): string {
  switch (event.kind) {
    case "accepted":
      return `${event.step_id} accepted submission ${event.submission_id} on attempt ${event.attempt}`;
    case "question":
    case "answer": {
      const label = event.kind === "question" ? "Question" : "Answer";
      return `${label} from ${event.from_step_id} to ${event.to_step_id} · ${event.body}`;
    }
    case "rejected":
      return `${event.step_id} rejected submission ${event.submission_id} and returned it to ${event.target_step_id}`;
    case "retry":
      return `${event.step_id} retried on attempt ${event.attempt}`;
    case "completed":
      return "Mock workflow completed";
  }
}

type DemoTraces = Record<"linear" | "collaborative", { events: DemoEvent[] }>;

function WorkflowDemo({ organization }: { organization: string }) {
  const [traces, setTraces] = useState<DemoTraces | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runDemo = async () => {
    setBusy(true);
    setTraces(null);
    setError(null);
    try {
      const { demo } = await studioRequest<{ demo: DemoTraces }>(organization, "workflow/demo", {});
      setTraces(demo);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2 rounded-control border border-border bg-page p-3 text-xs">
      <h3 className="font-semibold">Offline workflow demo</h3>
      <p className="text-muted">Run implementation, test, and review in linear and collaborative modes.</p>
      <button type="button" disabled={busy} onClick={() => void runDemo()}
        className={`${controlClass} font-medium hover:bg-surface disabled:opacity-50`}>
        Run mock workflow demo
      </button>
      <ErrorBanner message={error} title="Workflow demo error" />
      {busy && <p role="status" className="text-muted">Running mock workflow demo…</p>}
      {traces && (
        <div className="grid gap-3 sm:grid-cols-2">
          {(["linear", "collaborative"] as const).map((mode) => (
            <div key={mode} className="space-y-1 rounded-control border border-border bg-surface p-2.5">
              <h4 id={`demo-${mode}`} className="font-semibold">
                {mode === "linear" ? "Linear trace" : "Collaborative trace"}
              </h4>
              <ol aria-labelledby={`demo-${mode}`} className="list-decimal space-y-1 pl-4 text-muted">
                {traces[mode].events.map((event, index) => <li key={index}>{demoEventText(event)}</li>)}
              </ol>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function LocalWorkflowPreview({ flow, organizationId, teamId }: {
  flow: TeamFlow;
  organizationId: string;
  teamId?: string;
}) {
  const firstRole = flow.steps[0].role;
  return <div className="space-y-3 rounded-control border border-border bg-page p-3 text-xs">
    <div>
      <h3 className="font-semibold">{flow.name || displayName(flow.id)}</h3>
      <p className="mt-1 text-muted">Local session · {flow.id}{teamId && ` · ${teamId}`}</p>
    </div>
    <ol aria-label="Local workflow role order" className="grid gap-2 sm:grid-cols-2">
      {flow.steps.map((step, index) => (
        <li key={step.id} className="min-w-0 space-y-1 rounded-control border border-border bg-surface p-2.5">
          <h4 className="break-words font-semibold">{index + 1}. {displayName(step.role)} · {step.role}</h4>
          <dl className="space-y-1 break-words text-muted">
            {step.output && <div><dt className="inline font-medium text-secondary">Output</dt>{" "}<dd className="inline">{step.output}</dd></div>}
            <div><dt className="inline font-medium text-secondary">Declared policies</dt>{" "}<dd className="inline">{step.policies.join(", ") || "None declared"}</dd></div>
          </dl>
        </li>
      ))}
    </ol>
    <div className="space-y-2 text-secondary">
      {teamId ? <p>Work from the project folder assigned to <strong>{teamId}</strong> under{" "}
        <Link className="rr-focus font-semibold text-accent-mid hover:underline" to={"/settings?" + new URLSearchParams({ group: teamId })}>Team directories</Link>.
      </p> : <p>Work from the project folder.</p>}
      <h4 className="font-semibold text-ink">Start from a Codex chat</h4>
      <p>This requires a RealityRode Codex integration version that supports <code>workflow-start</code>. If the task belongs to an existing feature, confirm that the feature is attached to the current chat. Use the RealityRode hook launcher and current chat ID from the chat’s RealityRode notes.</p>
      <code className="block break-words rounded-control border border-border bg-surface p-2">
        &lt;hook launcher&gt; workflow-start --session "&lt;chat ID&gt;" --workflow {flow.id} --task "&lt;approved task summary&gt;" --check-only
      </code>
      <p>Check that the proposed workflow is <strong>{flow.id}</strong> and the first role is <strong>{firstRole}</strong>. When approved, run the same command without <code>--check-only</code>. Continue on the next Codex turn and verify the active organization, {teamId && "team, "}workflow, first step, policies, authorized paths and any linked feature.</p>
    </div>
    <div className="space-y-2 text-secondary">
      <h4 className="font-semibold text-ink">Admit a standalone CLI session</h4>
      <p>Use the project’s configured RealityRode interpreter with a fresh CLI session ID.</p>
      <code className="block break-words rounded-control border border-border bg-surface p-2">
        python -B -m pipeline.session_hook admit --check-only --org {organizationId} --workflow {flow.id} --session "&lt;fresh CLI session ID&gt;" --task "&lt;approved task&gt;" --provider "&lt;provider&gt;"
      </code>
      <p>To continue work on an existing feature, include <code>--feature "&lt;existing feature ID&gt;"</code> in both commands. The check should return <strong>{firstRole}</strong>.</p>
      <p>When approved, admit the fresh session without <code>--check-only</code>. Before starting work, verify the returned organization, {teamId && "team, "}workflow, first step, policies, authorized paths and any linked feature.</p>
    </div>
  </div>;
}

export function WorkflowSetup({
  organization,
  organizationId,
  workflows,
  catalogWorkflows,
  map,
  teams,
  teamId,
}: {
  organization: string;
  organizationId: string;
  workflows: WorkflowCatalogRow[];
  catalogWorkflows: WorkflowCatalogRow[];
  map?: TeamMap;
  teams: TeamGroup[];
  teamId?: string;
}) {
  const scoped = Boolean(teamId);
  const [task, setTask] = useState("");
  const [workflowId, setWorkflowId] = useState("");
  const [result, setResult] = useState<{ key: string; value: Awaited<ReturnType<typeof requestWorkflowPreview>> } | null>(null);
  const [run, setRun] = useState<StartedRun | null>(null);
  const [documentRunId, setDocumentRunId] = useState("");
  const [candidates, setCandidates] = useState<WorkflowCandidate[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const selection = plannerSelection(workflowId, catalogWorkflows, map, teams, teamId);
  const selectionKey = JSON.stringify([teamId, selection]);
  const current = result?.key === selectionKey ? result.value : undefined;
  const preview = current?.mode === "remote" ? current.preview : undefined;
  const canPreview = !busy && Boolean(task.trim()) && selection.mode !== "unavailable";

  const resetPreview = () => {
    setResult(null);
    setRun(null);
    setError(null);
  };

  const requestPreview = async () => {
    if (!canPreview) return;
    setBusy(true);
    resetPreview();
    setCandidates([]);
    try {
      const value = await requestWorkflowPreview(selection, task, teamId, async (payload) => {
        const response = await studioRequest<{ preview: WorkflowPreview }>(organization, "workflow/preview", payload);
        return response.preview;
      });
      setResult({ key: selectionKey, value });
    } catch (err) {
      if (!scoped && err instanceof StudioRequestError && err.candidates.length) {
        setCandidates(err.candidates);
        setError("More than one workflow matches this task. Choose a workflow and preview again.");
      } else {
        setError(workflowPlannerError(err));
      }
    } finally {
      setBusy(false);
    }
  };

  const startRun = async () => {
    if (!preview || !canStartWorkflowPreview(current) || run || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await studioRequest<{ run: StartedRun }>(organization, "workflow/start", {
        task: task.trim(),
        workflow_id: preview.workflow_id,
        ...(teamId ? { team_id: teamId } : {}),
      });
      setRun(result.run);
      setDocumentRunId(result.run.run_id);
    } catch (err) {
      setResult(null);
      setError(workflowPlannerError(err));
    } finally {
      setBusy(false);
    }
  };

  const options = new Map(workflows.map((workflow) => [workflow.id, workflow.id]));
  for (const candidate of candidates) options.set(candidate.workflow_id, candidate.name);
  const unavailable = selection.mode === "unavailable" ? selection.message : undefined;
  const steps = preview?.plan_only ? preview.workflow.steps.slice(0, 1) : preview?.workflow.steps;
  const edges = preview?.plan_only ? undefined : preview?.workflow.communication?.edges;
  const budgets = preview?.workflow.budgets;

  return (
    <section className="mb-4 space-y-3 rounded-control border border-border bg-surface p-4" aria-labelledby="workflow-setup">
      <h2 id="workflow-setup" className="text-sm font-semibold">{workflows.length ? "Plan a workflow run" : "Workflow tools"}</h2>
      <ErrorBanner message={error} title="Workflow request error" />
      {!scoped && workflows.length > 0 && <p className="text-xs text-muted">To preview a local team workflow, choose its team in the Team menu and select the workflow.</p>}
      {workflows.length > 0 && <form
        className="grid items-end gap-2 sm:grid-cols-[1fr_minmax(0,15rem)_auto]"
        onSubmit={(event) => {
          event.preventDefault();
          void requestPreview();
        }}
      >
        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium text-secondary">Task</span>
          <textarea
            rows={2}
            value={task}
            required
            disabled={busy}
            onChange={(event) => {
              setTask(event.target.value);
              setCandidates([]);
              resetPreview();
            }}
            className={controlClass}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="font-medium text-secondary">Workflow</span>
          <select
            value={workflowId}
            disabled={busy}
            aria-describedby={unavailable ? "workflow-selection-help" : undefined}
            onChange={(event) => {
              setWorkflowId(event.target.value);
              resetPreview();
            }}
            className={controlClass}
          >
            <option value="">{scoped ? "Select team workflow" : "Choose by task"}</option>
            {workflowId && !options.has(workflowId) && <option value={workflowId} disabled>{workflowId}</option>}
            {[...options].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
        <button type="submit" disabled={!canPreview}
          className={`${controlClass} font-medium hover:bg-surface disabled:opacity-50`}>
          Preview workflow
        </button>
      </form>}
      {unavailable && <p id="workflow-selection-help" role="status" className="text-xs text-warn">{unavailable}</p>}
      {current?.mode === "local" && <LocalWorkflowPreview flow={current.flow} organizationId={organizationId} teamId={teamId} />}
      {preview && (
        <div className="space-y-3 rounded-control border border-border bg-page p-3 text-xs">
          <div>
            <h3 className="font-semibold">{preview.workflow.name}</h3>
            <p className="mt-1 text-muted">{preview.workflow_id} · {preview.reason}</p>
            {preview.workflow.legacy && <p className="mt-1 text-warn">Select this local workflow explicitly to see how to start from your project folder.</p>}
            {preview.plan_only && <p className="mt-1 text-muted">Planning only · first stage</p>}
          </div>
          <ol className="grid gap-2 sm:grid-cols-2">
            {steps?.map((step, index) => (
              <li key={step.step_id} className="min-w-0 space-y-1 rounded-control border border-border bg-surface p-2.5">
                <h4 className="break-words font-semibold">{index + 1}. {step.step_id} · {step.role_id}</h4>
                <dl className="space-y-1 break-words text-muted">
                  <div><dt className="inline font-medium text-secondary">Output</dt>{" "}<dd className="inline">{step.output_contract}</dd></div>
                  <div><dt className="inline font-medium text-secondary">Required policies</dt>{" "}<dd className="inline">{step.required_policy_ids.join(", ") || "None declared"}</dd></div>
                  <div><dt className="inline font-medium text-secondary">Required checks</dt>{" "}<dd className="inline">{step.required_checks.join(", ") || "None declared"}</dd></div>
                  <div><dt className="inline font-medium text-secondary">Exclusive paths</dt>{" "}<dd className="inline">{step.exclusive_paths.join(", ") || "None declared"}</dd></div>
                  {!preview.workflow.legacy && (
                    <div><dt className="inline font-medium text-secondary">Attempt limit</dt>{" "}<dd className="inline">{step.attempt_limit}</dd></div>
                  )}
                  {!preview.workflow.legacy && index > 0 && (
                    <div><dt className="inline font-medium text-secondary">Rejection returns to</dt>{" "}<dd className="inline">{steps?.[index - 1].step_id}, the author of the input submission</dd></div>
                  )}
                </dl>
              </li>
            ))}
          </ol>
          {!preview.workflow.legacy && (
            <div className="space-y-2">
              <h4 className="font-semibold">Permitted channels</h4>
              {edges?.length ? (
                <ul className="list-disc space-y-1 pl-4 text-muted">
                  {edges.map((edge) => (
                    <li key={JSON.stringify([edge.from_step_id, edge.to_step_id])}>
                      {edge.from_step_id} → {edge.to_step_id} · {edge.kinds.join(", ")} · {edge.max_rounds} rounds · {edge.max_body_bytes} bytes
                    </li>
                  ))}
                </ul>
              ) : <p className="text-muted">No channels are allowed.</p>}
              {budgets && (
                <p className="text-muted">
                  {budgets.max_corrective_retries_per_edge} corrective retries per edge · {budgets.max_rejection_events} total rejections · {budgets.max_transport_retries} transport retries
                </p>
              )}
            </div>
          )}
          {canStartWorkflowPreview(current) && !run && (
            <button type="button" disabled={busy} onClick={() => void startRun()}
              className="rounded-control bg-accent px-3 py-1.5 font-medium text-white disabled:opacity-50">
              Start workflow
            </button>
          )}
          {run && (
            <p role="status" className="text-pass">
              Started run <span className="font-mono">{run.run_id}</span> · {run.status} · {run.active_step_id}
              {" · "}<Link className="rr-focus font-semibold text-accent-mid hover:underline" to={"/workflow?" + new URLSearchParams({
                flow: preview.workflow_id, view: "flow", execution: "managed:" + run.run_id,
                ...(teamId ? { group: teamId } : {}),
              })}>Follow run</Link>
            </p>
          )}
        </div>
      )}
      <WorkflowDocuments key={documentRunId} organization={organization} teamId={teamId} initialRunId={documentRunId} />
      {!scoped && workflows.length > 0 && <WorkflowDemo key={organization} organization={organization} />}
    </section>
  );
}
