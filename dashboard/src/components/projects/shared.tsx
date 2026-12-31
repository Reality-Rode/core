import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { StateMark } from "@/components/StateMark";
import { definitionName } from "@/lib/displayNames";
import { MAX_NAME, type FeatureStatus, type StatusKey } from "@/lib/projectBoard";
import { useSaving } from "./useBoardActions";

export const buttonClass = "rr-focus inline-flex min-h-11 items-center justify-center rounded-control border border-border bg-surface px-3 py-2 text-sm font-semibold text-fg hover:bg-page disabled:cursor-not-allowed disabled:opacity-60";
export const primaryClass = "rr-focus inline-flex min-h-11 items-center justify-center rounded-control bg-accent-mid px-3 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60";
export const fieldClass = "rr-focus min-h-11 w-full min-w-0 rounded-control border border-border bg-page px-3 py-2 text-sm text-fg";
export const linkClass = "rr-focus font-semibold text-accent-mid hover:underline";

const marks: Record<StatusKey, string> = { needs: "attention", attention: "attention", active: "active", quiet: "wait", done: "pass" };

export function StatusMark({ status }: { status: FeatureStatus }) {
  return <StateMark state={marks[status.key]} label={status.label} />;
}

export const roleName = (role: string | null) => role ? definitionName("role", role) : "Not recorded";

// Keeps the team query on links so other pages keep the selected team.
export function projectsLink(scopeQuery: string, view?: { feature: string } | { unsorted: string } | { view: "needs" }) {
  const params = new URLSearchParams(scopeQuery);
  if (view) for (const [key, value] of Object.entries(view)) params.set(key, value);
  return "/projects" + (params.size ? `?${params}` : "");
}

export function RenameForm({ label, name, title = name, hint, onSave }: {
  label: string;
  name: string;
  // What the heading shows, when it differs from the saved name.
  title?: string;
  hint: string;
  onSave: (name: string) => Promise<string | null>;
}) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(name);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const opener = useRef<HTMLButtonElement>(null);
  const restore = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const saving = useSaving();
  const errorId = useId();

  useEffect(() => {
    if (!open && restore.current) opener.current?.focus();
    restore.current = open;
  }, [open]);

  if (!open) return <button ref={opener} type="button" className={buttonClass} aria-label={`${label}: ${title}`} disabled={saving}
    onClick={() => { setValue(name); setError(""); setOpen(true); }}>{label}</button>;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    setBusy(true);
    setError("");
    const failure = await onSave(value.trim());
    setBusy(false);
    if (failure) {
      setError(failure);
      input.current?.focus();
    } else setOpen(false);
  }

  return <form onSubmit={submit} className="flex w-full max-w-md flex-col gap-2"
    onKeyDown={event => { if (event.key === "Escape" && !busy) setOpen(false); }}>
    <label className="flex flex-col gap-1 text-sm font-medium">{label}
      <input ref={input} autoFocus className={fieldClass} value={value} maxLength={MAX_NAME}
        aria-invalid={Boolean(error)} aria-describedby={error ? errorId : undefined}
        onChange={event => setValue(event.target.value)} />
    </label>
    {error && <p id={errorId} role="alert" className="text-sm text-fail">{error}</p>}
    <p className="text-xs text-muted">{hint}</p>
    <div className="flex flex-wrap gap-2">
      <button type="submit" disabled={saving} className={primaryClass}>{busy ? "Saving…" : "Save name"}</button>
      <button type="button" disabled={busy} className={buttonClass} onClick={() => setOpen(false)}>Cancel</button>
    </div>
  </form>;
}
