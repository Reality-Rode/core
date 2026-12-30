import { Sparkles } from "lucide-react";

type Props = {
  scope: string;
  enabled: boolean;
  busy: boolean;
  open: boolean;
  onToggle: () => void;
};

export function OrganizationManager({ scope, enabled, busy, open, onToggle }: Props) {
  return (
    <section aria-labelledby="manager-title"
      className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-control border border-border bg-surface px-4 py-3">
      <div className="min-w-0 flex-1 basis-72">
        <div className="flex flex-wrap items-center gap-2">
          <Sparkles size={16} aria-hidden="true" className="text-accent-mid" />
          <h2 id="manager-title" className="text-sm font-semibold">Organization Manager</h2>
          <span className="break-words text-xs text-secondary">Built-in role · {scope}</span>
        </div>
        <p className="mt-1 text-xs leading-5 text-secondary">
          Describe a role, policy or workflow. Review the draft before approving any changes.
        </p>
      </div>
      {enabled ? (
        <button type="button" disabled={busy} aria-expanded={open}
          aria-controls={open ? "manager-draft" : undefined} onClick={onToggle}
          className="rr-focus rounded-control bg-accent px-3 py-2 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50">
          {open ? "Hide draft" : "Draft with Agent"}
        </button>
      ) : <span className="text-xs text-secondary">Read only</span>}
    </section>
  );
}
