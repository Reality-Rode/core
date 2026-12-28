import { displayName, type MapProps, type TeamRole } from "@/lib/teamMap";
import { ArrowRight, Check, CircleDot, ShieldAlert, ShieldCheck, Users } from "lucide-react";

function short(value: string, limit = 116) {
  const clean = value.trim();
  return clean.length > limit ? `${clean.slice(0, limit).trimEnd()}…` : clean;
}

function RoleNode({ role, active, supporting, sharedCount, onClick }: {
  role: TeamRole; active: boolean; supporting: boolean; sharedCount: number; onClick: () => void;
}) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active}
      className={`relative z-10 h-full w-full rounded-xl border p-3 text-left transition hover:-translate-y-0.5 hover:border-accent/50 hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${active ? "border-accent bg-accent-tint/40 shadow-sm" : "border-border bg-page"}`}>
      <span className="flex items-start gap-2.5">
        <span className={`mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg ${supporting ? "bg-surface-subtle text-secondary" : "bg-accent-tint text-accent-mid"}`}><Users size={16} /></span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="font-semibold text-fg" title={role.id}>{displayName(role.id)}</span>
            {supporting && <span className="rounded-full border border-border bg-surface-subtle px-2 py-0.5 text-[10px] font-medium text-secondary">Supporting</span>}
          </span>
          <span className="mt-1 block text-xs leading-5 text-secondary">{short(role.responsibility, 92) || "Responsibility not provided"}</span>
          <span className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-muted"><ShieldCheck size={13} />{role.policies.length} policies{sharedCount > 0 && <span className="text-accent-mid">· {sharedCount} shared</span>}</span>
        </span>
        {active && <Check size={15} className="shrink-0 text-accent-mid" />}
      </span>
    </button>
  );
}

export function TeamChart({ team, flow, selected, onSelect, onSwitch }: Omit<MapProps, "flow"> & {flow?: MapProps["flow"]}) {
  function inspect(id: string) {
    onSelect(id);
    if (window.matchMedia("(max-width: 1279px)").matches) {
      document.getElementById("role-inspector")?.focus();
    }
  }
  const roles = team.roles ?? [];
  const activeRole = roles.find((role) => role.id === selected) ?? null;
  const stepRoleIds = new Set((flow?.steps ?? []).map((step) => step.role));
  const counts = new Map<string, number>();
  for (const role of roles) {
    for (const id of new Set(role.policies)) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  const sharedPolicies = new Set([...counts].filter(([, count]) => count > 1).map(([id]) => id));
  const connected = !flow ? roles : [...stepRoleIds].flatMap(id => roles.filter(role => role.id === id));
  const supporting = !flow ? [] : roles.filter(role => !stepRoleIds.has(role.id));

  if (!roles.length) return <div className="rounded-xl border border-dashed border-border bg-surface-subtle p-8 text-center text-sm text-secondary">No roles are available for this organization.</div>;

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(260px,320px)]">
      <section className="min-w-0 rounded-2xl border border-border bg-surface p-3 sm:p-5" aria-label="Organization role connections">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div><p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted">Organization map</p><h2 className="mt-1 text-lg font-semibold text-fg">{flow ? "Roles around the workflow" : "Organization roles"}</h2></div>
          <span className="rounded-full border border-border bg-page px-2.5 py-1 text-xs text-secondary">{roles.length} roles</span>
        </div>
        <div className="relative mx-auto max-w-3xl">
          <div className="relative z-10 mx-auto mb-5 w-fit max-w-full rounded-xl border border-accent/30 bg-page px-4 py-3 text-center shadow-sm">
            <span className="mx-auto mb-1 grid h-8 w-8 place-items-center rounded-full bg-accent text-white"><CircleDot size={16} /></span>
            <span className="block text-sm font-semibold text-fg">{flow ? displayName(flow.id) : "Organization"}</span>
            <span className="block text-xs text-secondary">{flow ? connected.length + " participating roles" : "No workflow defined"}</span>
            <span aria-hidden className="absolute left-1/2 top-full h-5 border-l border-accent/40" />
          </div>
          <div className="relative pl-5 sm:pl-7">
            <span aria-hidden="true" className="absolute bottom-5 left-[7px] right-1/2 top-0 rounded-tl-lg border-l border-t border-accent/40 sm:left-[11px]" />
            {connected.length > 0 ? <div className="grid gap-2.5 sm:grid-cols-2">
              {connected.map((role) => <div key={role.id} className="relative pl-3"><span aria-hidden="true" className="absolute left-[-18px] top-5 h-px w-5 bg-accent/35 sm:left-[-22px] sm:w-6" /><RoleNode role={role} active={role.id === selected} supporting={false} sharedCount={role.policies.filter((policy) => sharedPolicies.has(policy)).length} onClick={() => inspect(role.id)} /></div>)}
            </div> : <p className="rounded-lg border border-dashed border-border bg-page p-4 text-sm text-secondary">No workflow roles are connected yet.</p>}
            {supporting.length > 0 && <div className="mt-5 border-t border-border pt-4">
              <p className="mb-2 text-xs font-medium text-secondary">Supporting roles · organization context</p>
              <div className="grid gap-2.5 sm:grid-cols-2">{supporting.map((role) => <div key={role.id} className="relative pl-3"><span aria-hidden="true" className="absolute left-[-18px] top-5 h-px w-5 border-t border-dashed border-border sm:left-[-22px] sm:w-6" /><RoleNode role={role} active={role.id === selected} supporting sharedCount={role.policies.filter((policy) => sharedPolicies.has(policy)).length} onClick={() => inspect(role.id)} /></div>)}</div>
            </div>}
          </div>
        </div>
        {flow && <p className="mt-5 flex items-center gap-2 text-xs text-muted"><span className="h-px w-5 bg-accent/50" />Connected to selected workflow <span className="ml-2 h-px w-5 border-t border-dashed border-border" />Supporting organization role</p>}
      </section>

      <aside id="role-inspector" tabIndex={-1} className="min-w-0 scroll-mt-20 rounded-2xl border border-border bg-surface p-4 sm:p-5" aria-live="polite">
        {activeRole ? <>
          <div className="flex items-start justify-between gap-3"><div><p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted">Role details</p><h2 className="mt-1 break-words text-lg font-semibold text-fg">{displayName(activeRole.id)}</h2><p className="text-xs text-muted">{activeRole.id}</p></div><span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-accent-tint text-accent-mid"><Users size={17} /></span></div>
          <div className="mt-4 space-y-4">
            <section><h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Responsibility</h3><p className="mt-1.5 text-sm leading-6 text-secondary">{activeRole.responsibility || "No responsibility summary provided."}</p></section>
            <section><h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Expected output</h3><p className="mt-1.5 rounded-lg bg-surface-subtle p-3 text-sm leading-5 text-secondary">{activeRole.output || "No output summary provided."}</p></section>
            <section><h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Policies</h3>{activeRole.policies.length ? <ul className="mt-2 space-y-2">{activeRole.policies.map((id) => { const policy = team.policies.find((item) => item.id === id); const shared = sharedPolicies.has(id); return <li key={id} className={`rounded-lg border p-2.5 ${shared ? "border-accent/25 bg-accent-tint/30" : "border-border bg-page"}`}><span className="flex items-center gap-1.5 text-xs font-semibold text-fg"><ShieldCheck size={14} className={shared ? "text-accent-mid" : "text-muted"} />{displayName(id)}{shared && <span className="ml-auto rounded-full bg-page px-2 py-0.5 text-[10px] font-medium text-accent-mid">Shared</span>}</span><span className="mt-1 block text-xs leading-5 text-secondary">{policy?.summary || "Policy summary unavailable."}</span></li>; })}</ul> : <p className="mt-2 text-sm text-muted">No policies listed.</p>}</section>
            <section><h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted"><ShieldAlert size={14} />Forbidden</h3>{activeRole.forbidden.length ? <ul className="mt-2 space-y-1.5">{activeRole.forbidden.map((item, index) => <li key={`${index}-${item}`} className="rounded-lg border border-warn/20 bg-warn-tint/30 px-2.5 py-2 text-xs leading-5 text-secondary">{item}</li>)}</ul> : <p className="mt-2 text-sm text-muted">No forbidden actions listed.</p>}</section>
          </div>
          {flow && <button type="button" onClick={() => onSwitch()} className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-accent px-3 py-2.5 text-sm font-semibold text-white transition hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2">Open workflow map <ArrowRight size={16} /></button>}
        </> : <div className="flex min-h-64 flex-col items-center justify-center text-center"><Users size={22} className="text-muted" /><h2 className="mt-3 font-semibold text-fg">Select a role</h2><p className="mt-1 max-w-xs text-sm text-secondary">Choose any role node to inspect its responsibility, output, policies, and boundaries.</p></div>}
      </aside>
    </div>
  );
}
