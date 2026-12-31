import { useEffect, useId, useRef, useState } from "react";
import {
  AREAS, IMPACTS, LIMITS, BugReportError, bugReportsAvailable, dismissDraft, editDraft, listDrafts,
  type ReportDraft, type ReportFields,
} from "@/lib/bugReports";

const POLL_MS = 15_000;
const button = "rr-focus min-h-10 rounded-control border border-border bg-surface px-3 py-2 text-sm font-semibold text-fg disabled:opacity-60";
const input = "rr-focus mt-1 block w-full rounded-control border border-border bg-page px-3 py-2 text-sm font-normal text-fg";
const LABELS: Record<keyof ReportFields, string> = {
  area: "Where it happened", impact: "Impact", issue: "What happened", steps: "Steps to repeat it (optional)",
  environment: "Version, operating system or browser (optional)", email: "Email for a reply (optional)",
};

/** A notice that never takes focus. The customer opens the review, or ignores it. */
export function BugReportNotice({ organization }: { organization: string }) {
  const [drafts, setDrafts] = useState<ReportDraft[]>([]);
  const [reviewing, setReviewing] = useState<ReportDraft>();
  const [error, setError] = useState("");
  const available = bugReportsAvailable();

  useEffect(() => {
    if (!available) return;
    const controller = new AbortController();
    const load = () => {
      if (document.hidden) return;
      listDrafts(organization, controller.signal).then(setDrafts).catch(() => {
        if (!controller.signal.aborted) setDrafts([]);
      });
    };
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => { window.clearInterval(timer); controller.abort(); };
  }, [organization, available]);

  const forget = (id: string) => {
    setDrafts(items => items.filter(item => item.id !== id));
    setReviewing(undefined);
  };
  async function dismiss(id: string) {
    setError("");
    try {
      await dismissDraft(organization, id);
      forget(id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The draft was not dismissed.");
    }
  }

  const draft = drafts[0];
  return <>
    {draft && <section aria-label="Bug report draft" className="mx-auto mb-2 flex max-w-screen-2xl flex-wrap items-center gap-2 rounded-control border border-border bg-page px-3 py-2 text-sm">
      <p role="status" className="min-w-0 flex-1 basis-72">
        An agent noticed a possible Reality Rode problem ({draft.fields.area}). Would you like to review a report? Nothing has been sent.
        {drafts.length > 1 && ` ${drafts.length - 1} more waiting.`}
      </p>
      {error && <span role="alert" className="text-fail">{error}</span>}
      <button type="button" className={button} onClick={() => setReviewing(draft)}>Review</button>
      <button type="button" className={button} onClick={() => void dismiss(draft.id)}>Dismiss</button>
    </section>}
    {reviewing && <Review key={reviewing.id} organization={organization} initial={reviewing}
      onClose={() => setReviewing(undefined)} onDismissed={forget}
      onSaved={saved => setDrafts(items => items.map(item => item.id === saved.id ? saved : item))} />}
  </>;
}

function Review({ organization, initial, onClose, onDismissed, onSaved }: {
  organization: string; initial: ReportDraft; onClose: () => void;
  onDismissed: (id: string) => void; onSaved: (draft: ReportDraft) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [draft, setDraft] = useState(initial);
  const [fields, setFields] = useState(initial.fields);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<BugReportError>();
  const changed = (Object.keys(LIMITS) as (keyof ReportFields)[]).some(key => fields[key] !== draft.fields[key]);
  useEffect(() => { dialog.current?.showModal(); }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(undefined);
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof BugReportError ? reason : new BugReportError("The dashboard did not answer. Check that it is still running."));
      setBusy(false);
    }
  }
  const save = () => run(async () => {
    const saved = await editDraft(organization, draft, fields);
    setDraft(saved);
    setFields(saved.fields);
    onSaved(saved);
    setBusy(false);
  });
  const dismiss = () => run(async () => {
    await dismissDraft(organization, draft.id);
    onDismissed(draft.id);
  });

  const field = (key: keyof ReportFields) => {
    const props = {
      value: fields[key], disabled: busy, className: input,
      onChange: (event: { target: { value: string } }) => setFields({ ...fields, [key]: event.target.value }),
    };
    const options = key === "area" ? AREAS : key === "impact" ? IMPACTS : undefined;
    return <label key={key} className="block text-sm font-medium">{LABELS[key]}
      {options ? <select {...props}>{options.map(option => <option key={option}>{option}</option>)}</select>
        : key === "issue" || key === "steps" ? <textarea {...props} rows={key === "issue" ? 5 : 3} maxLength={LIMITS[key]} />
        : <input {...props} type={key === "email" ? "email" : "text"} autoComplete="off" maxLength={LIMITS[key]} />}
    </label>;
  };

  return <dialog ref={dialog} aria-labelledby={title} onClose={onClose}
    className="m-auto max-h-[calc(100dvh-1.5rem)] w-[min(40rem,calc(100vw-1.5rem))] max-w-none overflow-y-auto rounded-2xl border border-border bg-surface p-5 text-sm text-fg shadow-xl backdrop:bg-black/40">
    <h2 id={title} className="text-lg font-semibold">Review bug report draft</h2>
    <p className="mt-2">Nothing has been sent. This version can’t send reports, so you can only check, edit or dismiss the draft.</p>
    <p className="mt-2 text-secondary">The draft is meant for Reality Rode Support, to investigate the problem. How long support keeps reports has not been decided.
      Remove names, customer details and anything private. Don’t use this for a security problem.</p>
    <div className="mt-4 space-y-3">
      {(Object.keys(LIMITS) as (keyof ReportFields)[]).map(field)}
      <p className="text-secondary">Source: {draft.source} · Noticed {draft.observations === 1 ? "once" : `${draft.observations} times`} (the count is not part of the report)</p>
    </div>
    {error && <div role="alert" className="mt-3 rounded-control border border-fail/30 bg-fail-tint px-3 py-2 text-fail">
      <p>{error.message}</p>
      {error.findings.length > 0 && <ul className="mt-1 list-disc pl-5">{error.findings.map(item =>
        <li key={item.field + item.reason}>{LABELS[item.field].replace(" (optional)", "")}: looks like {item.reason}</li>)}</ul>}
    </div>}
    <div className="mt-4 flex flex-wrap justify-end gap-2">
      <button type="button" className={button} disabled={busy} onClick={() => void dismiss()}>Dismiss draft</button>
      <button type="button" className={button} disabled={busy} onClick={() => dialog.current?.close()}>{changed ? "Cancel changes" : "Close"}</button>
      <button type="button" className={button} disabled={busy || !changed} onClick={() => void save()}>Save changes</button>
    </div>
  </dialog>;
}
