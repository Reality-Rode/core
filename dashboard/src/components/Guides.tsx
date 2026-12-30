import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, ArrowDown, ArrowUp, BookOpen, FileText, Import, Plus, X } from "lucide-react";
import { GuideImport } from "@/components/GuideImport";
import {
  compareGuide, createGuideEditsMemory, describeGuideLink, emptyGuide, emptyStep, guideLinkKey,
  guideImageUrl, guideRequest, hasUnsavedGuideEdits, moveGuideStep, readGuideImport,
  type AgentPreview, type GuideDocument, type GuideEditor, type GuideRecord, type GuideSection, type GuideStep,
  type GuideSummary, type GuideTarget,
} from "@/lib/guides";

const control = "rr-focus rounded-control border border-border bg-surface px-2.5 py-1.5 text-xs font-semibold disabled:opacity-50";
const primary = "rr-focus rounded-control bg-accent px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50";
const input = "rr-focus w-full rounded-control border border-border bg-surface px-3 py-2 text-sm text-fg";
const panel = "rounded-control border border-border bg-surface p-4";
const subsection = "space-y-3 rounded-control border border-border bg-surface p-4";
const markdown = "whitespace-pre-wrap break-words rounded-control bg-surface-subtle p-3 font-mono text-xs";

const retainedEdits = createGuideEditsMemory();
type Reviewed = { preview: AgentPreview; stale_links: number[] };

function newId(prefix: string) {
  return `${prefix}-${crypto.randomUUID()}`;
}

function TextField({ label, value, change, rows }: {
  label: string; value: string; change: (value: string) => void; rows?: number;
}) {
  return <label className="block min-w-0 space-y-1 text-xs font-semibold">
    <span>{label}</span>
    {rows
      ? <textarea className={input} rows={rows} value={value} onChange={event => change(event.target.value)} />
      : <input className={input} value={value} onChange={event => change(event.target.value)} />}
  </label>;
}

function StepEditor({ step, index, count, sections, update, move, remove }: {
  step: GuideStep; index: number; count: number; sections: GuideSection[];
  update: (next: GuideStep) => void; move: (direction: -1 | 1) => void; remove: () => void;
}) {
  const name = step.title || "Untitled step";
  const referenceIds = step.section_ids;
  const possible = sections.filter(section => !referenceIds.includes(section.section_id));
  return <div className={subsection}>
    <header className="flex flex-wrap items-center justify-between gap-2">
      <h4 className="text-sm font-semibold">{index + 1}. {name}</h4>
      <div className="flex gap-1">
        <button className={control} type="button" aria-label={`Move step ${index + 1} up`}
          disabled={index === 0} onClick={() => move(-1)}><ArrowUp size={14} /></button>
        <button className={control} type="button" aria-label={`Move step ${index + 1} down`}
          disabled={index === count - 1} onClick={() => move(1)}><ArrowDown size={14} /></button>
        <button className={control} type="button" aria-label={`Remove step ${index + 1}`}
          disabled={count === 1} onClick={remove}><X size={14} /></button>
      </div>
    </header>
    <TextField label="Step title" value={step.title} change={title => update({ ...step, title })} />
    <TextField label="Action" rows={3} value={step.action} change={action => update({ ...step, action })} />
    <div className="grid gap-3 md:grid-cols-2">
      <TextField label="Success check" rows={3} value={step.success_check} change={success_check => update({ ...step, success_check })} />
      <TextField label="On failure" rows={3} value={step.failure_guidance} change={failure_guidance => update({ ...step, failure_guidance })} />
    </div>
    <label className="block space-y-1 text-xs font-semibold">
      <span>Attach a reference</span>
      <select className={input} value="" disabled={!possible.length} onChange={event => {
        if (event.target.value) update({ ...step, section_ids: [...referenceIds, event.target.value] });
      }}>
        <option value="">{possible.length ? "Select a section" : "No sections available to attach"}</option>
        {possible.map(section => <option key={section.section_id} value={section.section_id}>{section.title || "Untitled section"}</option>)}
      </select>
    </label>
    {referenceIds.length > 0 && <ul className="flex flex-wrap gap-1.5">
      {referenceIds.map(id => {
        const section = sections.find(item => item.section_id === id);
        const title = section?.title || (section ? "Untitled section" : "Missing section");
        return <li key={id}>
          <button type="button" className={`${control} inline-flex items-center gap-1 ${section ? "" : "text-fail"}`}
            aria-label={`Remove reference ${title}`}
            onClick={() => update({ ...step, section_ids: referenceIds.filter(item => item !== id) })}>
            {title} <X size={12} />
          </button>
        </li>;
      })}
    </ul>}
  </div>;
}

function GuideStepPreview({ step, sections }: { step: GuideStep; sections: GuideSection[] }) {
  return <div className={subsection}>
    <h4 className="text-sm font-semibold">{step.title || "Untitled step"}</h4>
    <div className="whitespace-pre-wrap break-words text-sm">{step.action}</div>
    <dl className="grid gap-3 md:grid-cols-2">
      <div><dt className="text-xs font-semibold text-pass">Success check</dt><dd className="mt-1 whitespace-pre-wrap break-words text-sm">{step.success_check}</dd></div>
      <div><dt className="text-xs font-semibold text-warn">On failure</dt><dd className="mt-1 whitespace-pre-wrap break-words text-sm">{step.failure_guidance}</dd></div>
    </dl>
    {step.section_ids.length > 0 && <p className="text-xs text-secondary">References · {step.section_ids.map(id => sections.find(section => section.section_id === id)?.title ?? "Missing section").join(" · ")}</p>}
  </div>;
}

function GuideStill({ section }: { section: GuideSection }) {
  const src = guideImageUrl(section.image_png);
  if (!src) return null;
  return <img className="max-h-72 max-w-full rounded-control border border-border object-contain"
    src={src} alt={section.title || "Guide reference image"} loading="lazy" />;
}

function Preview({ state, sections }: { state: Reviewed; sections: GuideSection[] }) {
  const { summary, step: read, errors } = state.preview;
  const step = read?.step;
  return <div className="space-y-3">
    {errors.length > 0 && <ul className="list-disc space-y-1 pl-5 text-sm text-fail">
      {errors.map((error, index) => <li key={index}>{error}</li>)}
    </ul>}
    {state.stale_links.length > 0 && <p className="text-sm text-fail">Replace or remove the unavailable agent links.</p>}
    {summary && <div className="rounded-control border border-border bg-surface-subtle p-3">
      <p className="text-xs font-semibold text-secondary">Admission hint</p>
      <p className="mt-1 text-sm font-semibold">{summary.title} <span className="font-normal text-secondary">· {summary.step_count} steps · v{summary.revision}</span></p>
      <p className="mt-1 whitespace-pre-wrap text-sm">{summary.description}</p>
    </div>}
    {step && <GuideStepPreview step={step} sections={sections} />}
  </div>;
}

function RevisionReview({ editor }: { editor: GuideEditor }) {
  const revisions = editor.record?.revisions ?? [];
  const latest = Math.max(0, ...revisions.map(row => row.revision));
  const [chosen, setChosen] = useState<number>();
  const revision = chosen ?? editor.record?.published_revision ?? latest;
  const baseline = revisions.find(row => row.revision === revision);
  const changes = useMemo(() => compareGuide(baseline?.document, editor.document), [baseline?.document, editor.document]);
  return <div className="space-y-3">
    <label className="block space-y-1 text-xs font-semibold">
      <span>Compare draft with</span>
      <select value={revision} className={input} onChange={event => setChosen(Number(event.target.value))}>
        <option value={0}>Empty Guide</option>
        {[...revisions].sort((left, right) => right.revision - left.revision).map(row =>
          <option key={row.revision} value={row.revision}>
            v{row.revision}{row.revision === editor.record?.published_revision ? " · Published" : ""}
          </option>)}
      </select>
    </label>
    {!changes.length && <p className="text-sm text-secondary">No differences.</p>}
    {changes.length > 0 && <div className="space-y-2">
      <p className="text-xs text-secondary">{changes.length} changed {changes.length === 1 ? "field" : "fields"}</p>
      {changes.map(change => <details className="rounded-control border border-border p-2.5" key={change.key}>
        <summary className="rr-focus cursor-pointer text-sm font-medium">{change.label}</summary>
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          <div className="min-w-0"><p className="mb-1 text-xs text-secondary">Previous</p><pre className={markdown}>{change.before || "—"}</pre></div>
          <div className="min-w-0"><p className="mb-1 text-xs text-secondary">Draft</p><pre className={markdown}>{change.after || "—"}</pre></div>
        </div>
      </details>)}
    </div>}
  </div>;
}

export function Guides({ organization, teamId, scopeLabel, teams, available }: {
  organization: string; teamId?: string; scopeLabel: string; teams?: { id: string; name: string }[]; available: boolean;
}) {
  if (!available) return <section className={panel}><p className="text-sm text-secondary">Open local Studio to manage Guides.</p></section>;
  if (!teamId) return <section aria-label="Select a team for Guides" className={panel}>
    <h2 className="text-sm font-semibold">Choose a team</h2>
    {teams === undefined ? <p className="mt-2 text-sm text-secondary">Loading installed teams…</p>
      : teams.length ? <ul className="mt-3 flex flex-wrap gap-2">
        {teams.map(team => <li key={team.id}>
          <Link className={control} to={`/studio?tab=guides&group=${encodeURIComponent(team.id)}`}>{team.name}</Link>
        </li>)}
      </ul> : <Link className={`${control} mt-3 inline-flex`} to="/workflow?setup=team">Create a team</Link>}
  </section>;
  return <TeamGuides key={`${organization}/${teamId}`} organization={organization} teamId={teamId} scopeLabel={scopeLabel} />;
}

function TeamGuides({ organization, teamId, scopeLabel }: { organization: string; teamId: string; scopeLabel: string }) {
  const importInput = useRef<HTMLInputElement>(null);
  const importButton = useRef<HTMLButtonElement>(null);
  const editorTitle = useRef<HTMLHeadingElement>(null);
  const focusAfterImport = useRef<"editor" | "button" | null>(null);
  const [importing, setImporting] = useState(false);
  const [catalog, setCatalog] = useState<GuideSummary[]>();
  const [targets, setTargets] = useState<GuideTarget[]>([]);
  const [restored] = useState(() => retainedEdits.load(organization, teamId));
  const [editor, setEditor] = useState<GuideEditor | undefined>(restored?.editor);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [review, setReview] = useState<Reviewed>();
  const [view, setView] = useState<"edit" | "review">("edit");
  const [stepId, setStepId] = useState("");
  const [paste, setPaste] = useState(restored?.paste ?? "");
  const [split, setSplit] = useState<GuideSection[] | undefined>(restored?.split);
  const [withdraw, setWithdraw] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const draft = editor?.document;
  const dirty = !!editor && editor.document !== editor.record?.draft;
  const unsaved = hasUnsavedGuideEdits({ editor, paste });

  useLayoutEffect(() => {
    retainedEdits.store(organization, teamId, { editor, paste, split });
  }, [organization, teamId, editor, paste, split]);
  useLayoutEffect(() => {
    if (importing || !focusAfterImport.current) return;
    const target = focusAfterImport.current === "editor" ? editorTitle : importButton;
    focusAfterImport.current = null;
    target.current?.focus();
  }, [importing]);
  const requestDocument = draft && { ...draft, tags: draft.tags.map(tag => tag.trim()).filter(Boolean) };

  useEffect(() => {
    const controller = new AbortController();
    guideRequest(organization, teamId, "list", {}, controller.signal).then(result => {
      setCatalog(result.guides);
      setTargets(result.targets);
    }).catch(cause => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not load Guides.");
    });
    return () => controller.abort();
  }, [organization, teamId, refresh]);

  function update(document: GuideDocument) {
    setEditor(current => current ? { ...current, document } : undefined);
    setReview(undefined);
    setNotice("");
    setWithdraw(false);
  }

  function show(document: GuideDocument, record?: GuideRecord) {
    setEditor({ document, record });
    setReview(undefined);
    setView("edit");
    setStepId("");
    setPaste("");
    setSplit(undefined);
    setWithdraw(false);
  }

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await task();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The Guide operation failed.");
    } finally {
      setBusy(false);
    }
  }

  function saveResult(guide: GuideRecord, message: string) {
    setEditor({ document: guide.draft, record: guide });
    setReview(undefined);
    setWithdraw(false);
    setNotice(message);
    setRefresh(value => value + 1);
  }

  const linked = new Set(draft?.links.map(guideLinkKey));
  const targetMap = new Map(targets.map(target => [guideLinkKey(target.link), target]));
  const changedLinks = draft?.links.some(link => !targetMap.has(guideLinkKey(link)));
  const canPublish = !!editor?.record && !dirty && !busy && !!review &&
    !review.preview.errors.length && !review.stale_links.length && !changedLinks;
  const selectedStep = draft?.steps.find(step => step.step_id === stepId) ?? draft?.steps[0];
  const libraryLocked = busy || unsaved || importing;

  return <div className="grid items-start gap-4 lg:grid-cols-[minmax(13rem,1fr)_minmax(0,3fr)]">
    <aside aria-label="Team Guide library" className={panel}>
      <div className="space-y-3">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><BookOpen size={16} /> {scopeLabel}</h2>
        <div className="flex flex-wrap gap-2">
          <button ref={importButton} type="button" className={primary} disabled={libraryLocked || !catalog} onClick={() => {
            setError("");
            setNotice("");
            setImporting(true);
          }}><Import size={14} className="mr-1 inline" />Import material</button>
          <button type="button" className={control} disabled={libraryLocked || !catalog} onClick={() => {
            setError("");
            setNotice("");
            show(emptyGuide(newId("guide"), teamId, newId("step")));
          }}><Plus size={14} className="mr-1 inline" />New Guide</button>
          <button type="button" className={control} disabled={libraryLocked || !catalog}
            onClick={() => importInput.current?.click()}>Import Guide JSON</button>
        </div>
        <input ref={importInput} hidden type="file" accept=".json,application/json" onChange={event => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = "";
          if (!file || libraryLocked || !catalog) return;
          void run(async () => {
            show(await readGuideImport(file, newId("guide"), teamId));
            setNotice("Guide imported as an unsaved draft.");
          });
        }} />
      </div>
      {!catalog && <p className="mt-3 text-sm text-secondary">{error ? "Library unavailable." : "Loading Guides…"}</p>}
      {!catalog && error && <button className={`${control} mt-2`} type="button" onClick={() => {
        setError("");
        setRefresh(value => value + 1);
      }}>Retry library</button>}
      {catalog?.length === 0 && <p className="mt-3 text-sm text-secondary">This team has no Guides yet.</p>}
      {catalog && catalog.length > 0 && <ul className="mt-3 space-y-1">
        {catalog.map(guide => <li key={guide.guide_id}>
          <button type="button" disabled={libraryLocked} aria-pressed={guide.guide_id === draft?.guide_id}
            className={`${control} w-full text-left aria-pressed:border-accent aria-pressed:bg-surface-subtle`}
            onClick={() => void run(async () => {
              const result = await guideRequest(organization, teamId, "get", { guide_id: guide.guide_id });
              setTargets(result.targets);
              show(result.guide.draft, result.guide);
            })}>
            <span className="block break-words text-sm">{guide.title}</span>
            <span className="font-normal text-secondary">{guide.published_revision ? `Published v${guide.published_revision}` : "Draft"}</span>
          </button>
        </li>)}
      </ul>}
    </aside>
    <div className="min-w-0 space-y-3">
      {error && <div role="alert" className="flex items-start gap-2 rounded-control border border-fail/30 px-3 py-2 text-sm text-fail">
        <AlertCircle size={16} className="mt-0.5 shrink-0" /> <span>{error}</span>
      </div>}
      {notice && <p role="status" className="rounded-control border border-pass/30 px-3 py-2 text-sm text-pass">{notice}</p>}
      {importing ? <GuideImport organization={organization} teamId={teamId} close={() => {
        focusAfterImport.current = "button";
        setImporting(false);
      }} generated={document => {
        focusAfterImport.current = "editor";
        setImporting(false);
        show(document);
        setView("review");
        setNotice("Draft generated. Review the steps and references before saving.");
      }} /> : editor && draft ? <section aria-label="Guide editor" className={panel}>
        <header className="mb-4 flex flex-wrap items-start justify-between gap-2 border-b border-border pb-3">
          <div className="min-w-0">
            <h2 ref={editorTitle} tabIndex={-1} className="rr-focus break-words text-lg font-semibold">{draft.title || "New Guide"}</h2>
            <p className="text-xs text-secondary">{editor.record?.published_revision ? `Published v${editor.record.published_revision} · ` : ""}{unsaved ? "Unsaved changes" : "Saved draft"}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={control} disabled={busy} aria-pressed={view === "edit"} onClick={() => setView("edit")}>Edit</button>
            <button type="button" className={control} disabled={busy} aria-pressed={view === "review"} onClick={() => setView("review")}>Review</button>
            <button type="button" className={primary} disabled={!dirty || busy} onClick={() => void run(async () => {
              if (!requestDocument) return;
              const result = await guideRequest(organization, teamId, "save", { document: requestDocument, expected_version: editor.record?.version ?? 0 });
              saveResult(result.guide, "Draft saved.");
            })}>Save draft</button>
            {(unsaved || error) && <button type="button" className={control} disabled={busy} onClick={() => void run(async () => {
              if (!editor.record) {
                setEditor(undefined);
                setPaste("");
                setSplit(undefined);
                return;
              }
              const result = await guideRequest(organization, teamId, "get", { guide_id: draft.guide_id });
              setTargets(result.targets);
              show(result.guide.draft, result.guide);
            })}>{unsaved ? "Discard unsaved changes" : "Reload Guide"}</button>}
          </div>
        </header>
        {view === "edit" ? <fieldset disabled={busy} className="min-w-0 space-y-5">
          <div className="grid gap-3 md:grid-cols-2">
            <TextField label="Title" value={draft.title} change={title => update({ ...draft, title })} />
            <TextField label="Owner" value={draft.owner} change={owner => update({ ...draft, owner })} />
          </div>
          <TextField label="When to use" rows={2} value={draft.description} change={description => update({ ...draft, description })} />
          <TextField label="Tags (comma separated)" value={draft.tags.join(",")} change={tags => update({ ...draft, tags: tags.split(",") })} />
          <section className="space-y-3 border-t border-border pt-4" aria-label="Reference sections">
            <div className="flex items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-semibold"><FileText size={16} /> Reference sections</h3>
              <button type="button" className={control} onClick={() => {
                setSplit(undefined);
                update({ ...draft, sections: [...draft.sections, { section_id: newId("section"), title: "", body: "" }] });
              }}>Add section</button>
            </div>
            <details className={subsection}>
              <summary className="rr-focus cursor-pointer text-sm font-medium">Paste a Markdown manual</summary>
              <TextField label="Manual Markdown" rows={5} value={paste} change={value => { setPaste(value); setSplit(undefined); }} />
              <button type="button" className={control} disabled={!paste.trim()} onClick={() => void run(async () => {
                const result = await guideRequest(organization, teamId, "split", { markdown: paste, existing_sections: draft.sections });
                setSplit(result.sections);
              })}>Preview sections</button>
              {split && <div className="space-y-2">
                <ol className="list-decimal space-y-1 pl-5 text-sm">
                  {split.map(section => <li key={section.section_id}>
                    <details className="rounded-control border border-border p-2.5">
                      <summary className="rr-focus cursor-pointer break-words font-medium">{section.title}</summary>
                      <pre className={`${markdown} mt-2`}>{section.body.slice(0, 500)}{section.body.length > 500 ? "…" : ""}</pre>
                    </details>
                  </li>)}
                </ol>
                <button type="button" className={primary} disabled={!split.length} onClick={() => {
                  update({ ...draft, sections: split });
                  setSplit(undefined);
                  setPaste("");
                }}>{draft.sections.length ? "Replace references with preview" : "Import sections"}</button>
              </div>}
            </details>
            {draft.sections.map(section => <details key={section.section_id} className={subsection}>
              <summary className="rr-focus break-words cursor-pointer text-sm font-medium">{section.title || "Untitled section"}</summary>
              <GuideStill section={section} />
              <TextField label="Section title" value={section.title} change={title => {
                setSplit(undefined);
                update({ ...draft, sections: draft.sections.map(item => item === section ? { ...section, title } : item) });
              }} />
              <TextField label="Section Markdown" value={section.body} rows={6} change={body => {
                setSplit(undefined);
                update({ ...draft, sections: draft.sections.map(item => item === section ? { ...section, body } : item) });
              }} />
              <button type="button" className={control} onClick={() => {
                setSplit(undefined);
                update({ ...draft, sections: draft.sections.filter(item => item !== section) });
              }}>Remove section</button>
            </details>)}
          </section>
          <section className="space-y-3 border-t border-border pt-4" aria-label="Ordered steps">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">Ordered steps</h3>
              <button type="button" className={control} onClick={() => update({
                ...draft, steps: [...draft.steps, emptyStep(newId("step"))],
              })}>Add step</button>
            </div>
            {draft.steps.map((step, index) => <StepEditor key={step.step_id} step={step} index={index} count={draft.steps.length}
              sections={draft.sections}
              update={next => update({ ...draft, steps: draft.steps.map(item => item === step ? next : item) })}
              move={direction => update({ ...draft, steps: moveGuideStep(draft.steps, index, direction) })}
              remove={() => update({ ...draft, steps: draft.steps.filter(item => item !== step) })} />)}
          </section>
          <section className="space-y-3 border-t border-border pt-4" aria-label="Agent links">
            <h3 className="text-sm font-semibold">Agent links</h3>
            <label className="block space-y-1 text-xs font-semibold">
              <span>Add a role, policy or workflow step</span>
              <select className={input} value="" onChange={event => {
                const target = targetMap.get(event.target.value);
                if (target) update({ ...draft, links: [...draft.links, target.link] });
              }}>
                <option value="">Select a link target</option>
                {targets.filter(target => !linked.has(guideLinkKey(target.link))).map(target =>
                  <option key={guideLinkKey(target.link)} value={guideLinkKey(target.link)}>{target.label}</option>)}
              </select>
            </label>
            {draft.links.map(link => {
              const key = guideLinkKey(link);
              const target = targetMap.get(key);
              const label = target?.label ?? describeGuideLink(link);
              return <div key={key} className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-border px-3 py-2 text-sm">
                <span>{label}{!target && <span className="ml-2 text-xs text-fail">Unavailable</span>}</span>
                <button type="button" className={control} aria-label={`Remove ${label}`}
                  onClick={() => update({ ...draft, links: draft.links.filter(item => item !== link) })}><X size={14} /></button>
              </div>;
            })}
          </section>
        </fieldset> : <div className="space-y-5">
          <section aria-label="Agent preview" className="space-y-3">
            <div className="flex flex-wrap items-end gap-2">
              <label className="block min-w-0 flex-1 space-y-1 text-xs font-semibold">
                <span>Agent step preview</span>
                <select className={input} disabled={busy} value={selectedStep?.step_id ?? ""} onChange={event => {
                  setStepId(event.target.value);
                  setReview(undefined);
                }}>
                  {!selectedStep && <option value="">No steps</option>}
                  {draft.steps.map((step, index) => <option key={step.step_id} value={step.step_id}>{index + 1}. {step.title || "Untitled step"}</option>)}
                </select>
              </label>
              <button type="button" className={control} disabled={busy} onClick={() => void run(async () => {
                if (!requestDocument) return;
                const result = await guideRequest(organization, teamId, "preview", { document: requestDocument, step_id: selectedStep?.step_id ?? null });
                setTargets(result.targets);
                setReview(result);
              })}>Preview and validate</button>
            </div>
            {review ? <Preview state={review} sections={draft.sections} />
              : selectedStep && <GuideStepPreview step={selectedStep} sections={draft.sections} />}
          </section>
          {draft.sections.some(section => section.image_png) && <section aria-label="Reference stills" className="space-y-3 border-t border-border pt-4">
            <h3 className="text-sm font-semibold">Reference stills</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              {draft.sections.filter(section => section.image_png).map(section => <figure key={section.section_id} className={subsection}>
                <GuideStill section={section} />
                <figcaption className="break-words text-xs text-secondary">{section.title}</figcaption>
              </figure>)}
            </div>
          </section>}
          <section aria-label="Revision comparison" className="space-y-3 border-t border-border pt-4">
            <h3 className="text-sm font-semibold">Compare revisions</h3>
            <RevisionReview key={draft.guide_id} editor={editor} />
          </section>
          <div className="space-y-2 border-t border-border pt-4">
            {!canPublish && !busy && <p className="text-xs text-secondary">Save the draft and pass validation before publishing.</p>}
            <div className="flex flex-wrap gap-2">
              <button type="button" className={primary} disabled={!canPublish} onClick={() => void run(async () => {
                if (!editor.record) return;
                const result = await guideRequest(organization, teamId, "publish", { guide_id: draft.guide_id, expected_version: editor.record.version });
                saveResult(result.guide, `Published v${result.guide.published_revision} to ${scopeLabel}.`);
              })}>Publish Guide</button>
              {editor.record?.published_revision && !withdraw &&
                <button type="button" className={control} disabled={busy || dirty} onClick={() => setWithdraw(true)}>Withdraw Guide</button>}
            </div>
            {withdraw && editor.record && <div className="space-y-2 rounded-control border border-warn/30 p-3">
              <p className="text-sm">Withdrawing blocks agent access, including open checkpoints. The draft and revision history remain available in Studio.</p>
              <div className="flex gap-2">
                <button type="button" className={control} disabled={busy || dirty} onClick={() => void run(async () => {
                  if (!editor.record) return;
                  const result = await guideRequest(organization, teamId, "withdraw", { guide_id: draft.guide_id, expected_version: editor.record.version });
                  saveResult(result.guide, "Guide withdrawn.");
                })}>Confirm withdrawal</button>
                <button type="button" className={control} disabled={busy} onClick={() => setWithdraw(false)}>Cancel</button>
              </div>
            </div>}
          </div>
        </div>}
      </section> : catalog && <section className={panel}>
        <h2 className="text-sm font-semibold">Create a Guide for {scopeLabel}</h2>
        <p className="mt-1 text-sm text-secondary">Start with lesson notes, a manual, captions or a public lesson page.</p>
      </section>}
    </div>
  </div>;
}
