import { useState } from "react";
import { Link } from "react-router-dom";
import { ErrorBanner } from "@/components/shell";
import { studioRequest, StudioRequestError, type WorkflowCandidate } from "@/components/CodexSetup";
import { WorkflowDocuments } from "@/components/WorkflowDocuments";
import type { WorkflowCatalogRow } from "@/lib/api";
import type { SectionEdits } from "@/lib/studioDrafts";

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

type WorkflowStep = {
  step_id: string;
  role_id: string;
  required_policy_ids: string[];
  exclusive_paths: string[];
  output_contract: string;
  required_checks: string[];
  attempt_limit: number;
};

type WorkflowEdge = {
  from_step_id: string;
  to_step_id: string;
  kinds: string[];
  max_rounds: number;
  max_body_bytes: number;
};

type WorkflowPreview = {
  workflow_id: string;
  reason: string;
  plan_only: boolean;
  workflow: {
    name: string;
    legacy: boolean;
    steps: WorkflowStep[];
    communication?: { edges: WorkflowEdge[] };
    budgets?: {
      max_corrective_retries_per_edge: number;
      max_rejection_events: number;
      max_transport_retries: number;
    };
  };
};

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

export function WorkflowSetup({
  organization,
  workflows,
  scoped = false,
  teamId,
}: {
  organization: string;
  workflows: WorkflowCatalogRow[];
  scoped?: boolean;
  teamId?: string;
}) {
  const [task, setTask] = useState("");
  const [workflowId, setWorkflowId] = useState("");
  const [preview, setPreview] = useState<WorkflowPreview | null>(null);
  const [run, setRun] = useState<StartedRun | null>(null);
  const [documentRunId, setDocumentRunId] = useState("");
  const [candidates, setCandidates] = useState<WorkflowCandidate[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canPreview = !busy && Boolean(task.trim()) && (!scoped || workflows.some(({ id }) => id === workflowId));

  const resetPreview = () => {
    setPreview(null);
    setRun(null);
    setError(null);
  };

  const requestPreview = async () => {
    if (!canPreview) return;
    setBusy(true);
    resetPreview();
    setCandidates([]);
    try {
      const result = await studioRequest<{ preview: WorkflowPreview }>(organization, "workflow/preview", {
        task: task.trim(),
        ...(workflowId ? { workflow_id: workflowId } : {}),
        ...(teamId ? { team_id: teamId } : {}),
      });
      if (scoped && result.preview.workflow_id !== workflowId) {
        setError("The returned workflow does not match this team’s selection.");
        return;
      }
      setPreview(result.preview);
    } catch (err) {
      if (!scoped && err instanceof StudioRequestError && err.candidates.length) {
        setCandidates(err.candidates);
        setError("More than one workflow matches this task. Choose a workflow and preview again.");
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setBusy(false);
    }
  };

  const startRun = async () => {
    if (!preview || preview.workflow.legacy || run || busy) return;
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
      setPreview(null);
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const options = new Map(workflows.map((workflow) => [workflow.id, workflow.id]));
  for (const candidate of candidates) options.set(candidate.workflow_id, candidate.name);
  const steps = preview?.plan_only ? preview.workflow.steps.slice(0, 1) : preview?.workflow.steps;
  const edges = preview?.plan_only ? undefined : preview?.workflow.communication?.edges;
  const budgets = preview?.workflow.budgets;

  return (
    <section className="mb-4 space-y-3 rounded-control border border-border bg-surface p-4" aria-labelledby="workflow-setup">
      <h2 id="workflow-setup" className="text-sm font-semibold">{workflows.length ? "Plan a workflow run" : "Workflow tools"}</h2>
      <ErrorBanner message={error} title="Workflow request error" />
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
            onChange={(event) => {
              setWorkflowId(event.target.value);
              resetPreview();
            }}
            className={controlClass}
          >
            <option value="">{scoped ? "Select team workflow" : "Choose by task"}</option>
            {[...options].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
        <button type="submit" disabled={!canPreview}
          className={`${controlClass} font-medium hover:bg-surface disabled:opacity-50`}>
          Preview workflow
        </button>
      </form>}
      {preview && (
        <div className="space-y-3 rounded-control border border-border bg-page p-3 text-xs">
          <div>
            <h3 className="font-semibold">{preview.workflow.name}</h3>
            <p className="mt-1 text-muted">{preview.workflow_id} · {preview.reason}</p>
            {preview.workflow.legacy && <p className="mt-1 text-warn">Use legacy admission to start this workflow.</p>}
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
          {!preview.workflow.legacy && !run && (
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
