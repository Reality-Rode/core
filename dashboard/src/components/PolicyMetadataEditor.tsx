import { useId, useState } from "react";
import { stageBulkPolicyMetadata, type PolicyMetadata, type PolicyMetadataUpdate } from "@/lib/api";

import { metadataDraft, metadataFromDraft, metadataUpdate, type MetadataDraft } from "@/lib/policyMetadata";

const field = "rounded-control border border-border bg-page px-2.5 py-1.5 text-sm";

export function PolicyMetadataFields({ draft, onChange, disabled }: {
  draft: MetadataDraft;
  onChange: (next: MetadataDraft) => void;
  disabled?: boolean;
}) {
  const tagHint = useId();
  return <fieldset disabled={disabled} className="grid gap-3">
    <label className="grid gap-1 text-xs font-medium">
      Title
      <input className={field} value={draft.title} maxLength={120}
        onChange={event => onChange({ ...draft, title: event.target.value })} />
    </label>
    <label className="grid gap-1 text-xs font-medium">
      Description
      <textarea className={field} value={draft.description} rows={2} maxLength={320}
        onChange={event => onChange({ ...draft, description: event.target.value })} />
    </label>
    <label className="grid gap-1 text-xs font-medium">
      Tags
      <input className={field} value={draft.tags} aria-describedby={tagHint}
        onChange={event => onChange({ ...draft, tags: event.target.value })} />
      <span id={tagHint} className="text-secondary">Separate tags with commas. Use letters, numbers, hyphens or underscores.</span>
    </label>
    {metadataFromDraft(draft).tags.length === 0 &&
      <p className="text-xs text-warn">No tags added. You can still save and review this policy.</p>}
  </fieldset>;
}

type BulkPolicy = { id: string; metadata: PolicyMetadata };

export function BulkPolicyMetadataEditor({ organization, policies, onStaged, onClose }: {
  organization: string;
  policies: BulkPolicy[];
  onStaged: (ids: string[]) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [drafts, setDrafts] = useState<Record<string, MetadataDraft>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selected = policies.filter(policy => drafts[policy.id]);
  const available = policies.filter(policy => !drafts[policy.id] &&
    (policy.metadata.title + " " + policy.id).toLowerCase().includes(query.trim().toLowerCase()));

  const updates = selected.flatMap(({ id, metadata }): PolicyMetadataUpdate[] => {
    const patch = metadataUpdate(id, metadata, drafts[id]);
    return patch ? [patch] : [];
  });

  async function stage() {
    setBusy(true);
    setError("");
    try {
      const result = await stageBulkPolicyMetadata(organization, updates);
      onStaged(result.proposals.map(proposal => proposal.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return <div className="space-y-4 text-sm">
    <p className="text-secondary">Select up to 25 policies. Changed fields are staged for review in Organization proposals.</p>
    <label className="grid gap-1 font-medium">
      Find policies
      <input className={field} value={query} onChange={event => setQuery(event.target.value)} />
    </label>
    <div className="max-h-48 space-y-1 overflow-y-auto rounded-control border border-border p-2">
      {available.map(({ id, metadata }) => <button key={id} type="button" disabled={busy || selected.length >= 25}
        className="rr-focus block w-full rounded-control px-2 py-1.5 text-left hover:bg-page disabled:opacity-50"
        onClick={() => setDrafts(previous => ({ ...previous, [id]: metadataDraft(metadata) }))}>
        Add {metadata.title || id}
      </button>)}
      {available.length === 0 && <p className="p-2 text-xs text-secondary">No matching policies to add.</p>}
    </div>
    {selected.map(({ id, metadata }) => <section key={id} className="space-y-3 rounded-control border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="min-w-0 break-words font-semibold">{metadata.title || id}</h3>
        <button type="button" className="rr-focus text-xs underline" disabled={busy}
          aria-label={"Remove " + (metadata.title || id)}
          onClick={() => setDrafts(previous => {
            const next = { ...previous };
            delete next[id];
            return next;
          })}>Remove</button>
      </div>
      <PolicyMetadataFields draft={drafts[id]} disabled={busy}
        onChange={draft => setDrafts(previous => ({ ...previous, [id]: draft }))} />
    </section>)}
    {error && <p role="alert" className="text-fail">{error}</p>}
    <div className="flex justify-end gap-2">
      <button type="button" className="rr-focus rounded-control border border-border px-3 py-2" disabled={busy} onClick={onClose}>Close</button>
      <button type="button" className="rr-focus rounded-control bg-accent px-3 py-2 font-medium text-white disabled:opacity-50"
        disabled={busy || updates.length === 0} onClick={() => void stage()}>
        {busy ? "Stagingâ€¦" : "Stage metadata changes"}
      </button>
    </div>
  </div>;
}
