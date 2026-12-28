import { organizationPath } from "@/lib/organizationPath";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, AlertTriangle, BookOpenText, Building2, ChartScatter, ClipboardList, FilePenLine, FlaskConical,
  GitBranch, LayoutDashboard, Search, Settings, UserRound, Wallet, X,
} from "@/components/icons";
import { cn } from "@/lib/cn";

const GROUPS = [
  { title: "Start", items: [{ to: "/", label: "Overview", icon: LayoutDashboard, end: true }] },
  { title: "Daily work", items: [
    { to: "/workflow", label: "Work in progress", icon: GitBranch },
    { to: "/traces", label: "Activity history", icon: Activity },
    { to: "/agents", label: "Roles and rules", icon: UserRound },
  ] },
  { title: "Quality and cost", items: [
    { to: "/evals", label: "Quality checks", icon: ClipboardList },
    { to: "/correlation", label: "Score analysis", icon: ChartScatter },
    { to: "/economics", label: "Cost and efficiency", icon: Wallet },
    { to: "/experiments", label: "Changes tested", icon: FlaskConical },
  ] },
  { title: "Administration", items: [
    { to: "/knowledge", label: "Instructions and policies", icon: BookOpenText },
    { to: "/studio", label: "Review changes", icon: FilePenLine },
    { to: "/settings", label: "Data and settings", icon: Settings },
  ] },
];

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  return <nav aria-label="Main navigation" className="flex flex-col gap-5 px-3 py-4">
    {GROUPS.map((group) => <section key={group.title} aria-label={group.title}>
      <h2 className="px-3 pb-1.5 text-[.6875rem] font-semibold uppercase tracking-[.12em] text-muted">{group.title}</h2>
      <div className="flex flex-col gap-0.5">{group.items.map((item) => <NavLink
        key={item.to} to={item.to} end={"end" in item ? item.end : false} onClick={onNavigate}
        className={({ isActive }) => cn(
          "rr-nav-link rr-focus flex min-h-10 items-center gap-3 rounded-control border-l-[3px] px-3 py-2 text-[.8125rem] transition-colors",
          isActive ? "border-accent-mid bg-white font-semibold text-fg shadow-sm" : "border-transparent text-secondary hover:bg-white/80 hover:text-fg",
        )}
      >
        <item.icon size={17} className="shrink-0" aria-hidden="true" />
        <span>{item.label}</span>
      </NavLink>)}</div>
    </section>)}
  </nav>;
}

export function Shell() {
  const [orgs, setOrgs] = useState<{ id: string; name: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const menu = useRef<HTMLDialogElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const orgId = decodeURIComponent(window.location.pathname.split("/")[2] || "default");
  const location = useLocation();
  useEffect(() => {
    fetch("/api/orgs").then(async (res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setOrgs(await res.json());
    }).catch(() => setError("Organization list is unavailable. The current view is still available."));
  }, []);
  useEffect(() => setMenuOpen(false), [location.pathname]);
  useEffect(() => {
    const dialog = menu.current;
    if (!dialog) return;
    if (!menuOpen) {
      if (dialog.open) dialog.close();
      return;
    }
    dialog.showModal();
    const desktop = window.matchMedia("(min-width: 48rem)");
    const close = () => { if (desktop.matches) setMenuOpen(false); };
    desktop.addEventListener("change", close);
    return () => desktop.removeEventListener("change", close);
  }, [menuOpen]);

  const changeOrg = (next: string) => {
    window.location.assign(organizationPath(next, location.pathname));
  };

  return <div className="flex min-h-screen bg-page text-fg">
    <aside className="hidden w-[15.5rem] shrink-0 border-r border-border bg-sidebar md:sticky md:top-0 md:flex md:h-screen md:flex-col md:overflow-y-auto">
      <div className="flex h-[5.25rem] shrink-0 items-center border-b border-border px-5">
        <img src="/reality-rode-logo.png" alt="RealityRode" className="h-12 max-w-full object-contain object-left" />
      </div>
      <Navigation />
      <div className="mt-auto border-t border-border px-5 py-3 text-[.6875rem] text-muted">Local workspace</div>
    </aside>
    <main className="min-w-0 flex-1">
      <header className="sticky top-0 z-20 border-b border-border bg-surface/95 px-3 backdrop-blur-sm sm:px-6">
        <div className="mx-auto flex min-h-[4.25rem] max-w-screen-2xl items-center gap-2.5 sm:gap-4">
          <button ref={menuButton} type="button" aria-controls="navigation-menu" aria-haspopup="dialog" className="rr-focus inline-flex size-11 shrink-0 items-center justify-center rounded-control border border-border bg-surface text-secondary md:hidden" aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"} aria-expanded={menuOpen} onClick={() => setMenuOpen((open) => !open)}>
            {menuOpen ? <X size={19} /> : <span className="flex flex-col gap-1" aria-hidden="true"><span className="h-0.5 w-4 rounded bg-current" /><span className="h-0.5 w-4 rounded bg-current" /><span className="h-0.5 w-4 rounded bg-current" /></span>}
          </button>
          <div className="hidden size-9 shrink-0 place-items-center rounded-xl bg-page text-secondary md:grid"><Building2 size={18} aria-hidden="true" /></div>
          <label className="flex min-w-0 max-w-[44%] items-center gap-1 text-sm sm:max-w-56">
            <Building2 size={16} className="shrink-0 text-muted md:hidden" aria-hidden="true" />
            <span className="sr-only">Organization</span>
            <select className="rr-focus min-w-0 max-w-full border-0 bg-transparent py-2 pr-1 text-sm font-medium text-fg" aria-label="Organization" value={orgId} onChange={(event) => changeOrg(event.target.value)}>
              {!orgs.some((org) => org.id === orgId) && <option value={orgId}>{orgId}</option>}
              {orgs.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}
            </select>
          </label>
          {location.pathname !== "/evals" && <SearchInput orgId={orgId} />}
        </div>
        {error && <div role="status" className="mx-auto max-w-screen-2xl pb-2 text-xs text-muted">{error}</div>}
      </header>
      <dialog ref={menu} id="navigation-menu" aria-label="Navigation menu"
        className="fixed inset-y-0 left-0 m-0 h-dvh max-h-dvh w-[min(20rem,88vw)] overflow-y-auto border-r border-border bg-sidebar text-fg shadow-float backdrop:bg-black/30"
        onClose={() => { setMenuOpen(false); menuButton.current?.focus(); }}
        onClick={(event) => { if (event.target === event.currentTarget && event.clientX > event.currentTarget.getBoundingClientRect().right) setMenuOpen(false); }}>
        <div className="flex items-center justify-between border-b border-border px-4 py-2">
          <strong>Navigation</strong>
          <button type="button" className="rr-focus grid size-11 place-items-center" aria-label="Close navigation menu" onClick={() => setMenuOpen(false)}><X size={19} /></button>
        </div>
        <Navigation onNavigate={() => setMenuOpen(false)} />
      </dialog>
      <Outlet />
    </main>
  </div>;
}

export function ErrorBanner({ message, title = "Data load error" }: { message: string | null | undefined; title?: string }) {
  if (!message) return null;
  return <div role="alert" className="mb-4 flex items-start gap-2.5 rounded-control border border-fail/30 bg-fail-tint px-4 py-3 text-sm text-fail">
    <AlertTriangle className="mt-0.5 shrink-0" size={16} aria-hidden="true" />
    <div className="min-w-0"><p className="font-medium">{title}</p>{message.startsWith("Failed to load /data/") ? <>
      <p className="mt-1 text-sm">Refresh the page to try again. If this continues, check the sources in Data and settings.</p>
      <details className="mt-2 text-xs"><summary className="cursor-pointer">Technical details</summary><p className="mt-1 break-words">{message}</p></details>
    </> : <p className="mt-0.5 text-xs">{message}</p>}</div>
  </div>;
}

export function EmptyState({ title, hint }: { title: string; hint: string }) {
  return <div className="rounded-control border border-dashed border-border bg-surface px-6 py-12 text-center"><p className="text-sm font-medium">{title}</p><p className="mt-2 text-sm text-muted">{hint}</p></div>;
}

export function Page({ title, lede, children }: { title: string; lede?: string; children: ReactNode }) {
  return <div className="mx-auto w-full max-w-screen-2xl px-4 py-5 sm:px-6 sm:py-6 md:px-8 md:py-8">
    <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
    {lede && <p className="mt-1 max-w-2xl text-sm text-secondary">{lede}</p>}
    <div className="mt-5 sm:mt-6">{children}</div>
  </div>;
}

function SearchInput({ orgId }: { orgId: string }) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  useEffect(() => setQuery(""), [orgId]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const params = new URLSearchParams();
    if (query.trim()) params.set("q", query.trim());
    navigate(`/evals${params.size ? `?${params.toString()}` : ""}`);
  };
  return <form onSubmit={submit} role="search" className="relative ml-auto flex min-w-0 max-w-[13rem] flex-1 items-center sm:max-w-sm">
    <Search size={16} className="pointer-events-none absolute left-3 text-muted" aria-hidden="true" />
    <input aria-label="Find a check" type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search" className="rr-focus h-10 w-full min-w-0 rounded-xl border border-border bg-page py-2 pl-9 pr-3 text-sm placeholder:text-muted" />
    <span className="sr-only">Press Enter to search Quality checks.</span>
  </form>;
}
