import { ShieldCheck } from "@/components/icons";

/** Built-in guidance shown for every Studio organization and team. */
export function FolderAccessPolicy() {
  return (
    <section aria-labelledby="folder-access-policy-title" className="rounded-control border border-accent/25 bg-accent-tint/40 p-3 text-xs leading-5">
      <h3 id="folder-access-policy-title" className="flex items-center gap-2 font-semibold text-fg">
        <ShieldCheck size={14} aria-hidden="true" /> Local folder access
        <span className="rounded-pill border border-border bg-surface px-1.5 py-0.5 text-[10px] font-medium text-muted">Core policy · all teams</span>
      </h3>
      <p className="mt-1.5 text-secondary">When folder permissions block an engineer, request access through the native permission prompt or ask the user in chat. State the exact minimum local folder, whether access is read or write, and why it is needed for this task.</p>
      <p className="mt-1.5 font-medium text-ink">Wait for explicit approval. Denial or silence keeps the operation blocked. Approval covers only the stated folder and action for this task. Never expand a role, assignment, or sandbox, and never treat approval as a lasting grant.</p>
    </section>
  );
}
