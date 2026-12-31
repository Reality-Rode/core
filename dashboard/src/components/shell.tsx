import { organizationPath } from "@/lib/organizationPath";
import { Suspense, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, AlertTriangle, BookOpenText, Building2, ChartScatter, ClipboardList, FilePenLine, FlaskConical,
  FolderKanban, GitBranch, LayoutDashboard, Moon, Search, Settings, Sun, UserRound, Wallet, X,
} from "@/components/icons";
import { cn } from "@/lib/cn";
import { checkDashboardUpdate, isAuthoringAvailable, isPhoneView, updateDashboard } from "@/lib/api";
import { TeamScopeContext, useCatalogNames, useTeamScope } from "@/lib/teamScope";
import { useWorkflowSnapshot } from "@/lib/useWorkflowSnapshot";
import { teamSelectionFromQuery, type TeamGroup } from "@/lib/teamMap";
import { starters } from "@/lib/teamSetup";
import { explorerView } from "@/lib/studioCatalog";
import { useNeedsYou } from "@/lib/needsYou";
import { saveTheme, type Theme } from "@/lib/theme";
import { hasUnstoredDrafts } from "@/lib/studioDrafts";
import { TeamLibrary } from "./TeamLibrary";
import { ErrorBoundary } from "./ErrorBoundary";
import { BugReportNotice } from "./BugReportReview";

const GROUPS = [
  { title: "Start", items: [
    { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
    { to: "/projects", label: "Projects", icon: FolderKanban },
  ] },
  { title: "Daily work", items: [
    { to: "/workflow", label: "Teams and workflows", icon: GitBranch },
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
    { to: "/studio", label: "Studio", icon: FilePenLine },
    { to: "/settings", label: "Data and settings", icon: Settings },
  ] },
];

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const {scopeQuery, needs} = useTeamScope();
  const waiting = needs.items.length;
  const location = useLocation();
  const flow = ["/workflow", "/traces"].includes(location.pathname) ? new URLSearchParams(location.search).get("flow") : null;
  const activityQuery = new URLSearchParams(scopeQuery);
  if (flow) activityQuery.set("flow", flow);
  const search = (pathname: string) => {
    const value = ["/workflow", "/traces"].includes(pathname) ? activityQuery.toString() : scopeQuery;
    return value ? "?" + value : "";
  };
  return <nav aria-label="Main navigation" className="flex flex-col gap-5 px-3 py-4">
    {isPhoneView() && <a href="/" className="rr-focus flex min-h-11 items-center gap-3 rounded-control bg-accent-mid px-3 py-2 text-sm font-semibold text-white">
      <ClipboardList size={17} className="shrink-0" aria-hidden="true" />Approve proposals</a>}
    {GROUPS.map((group) => <section key={group.title} aria-label={group.title}>
      <h2 className="px-3 pb-1.5 text-[.6875rem] font-semibold uppercase tracking-[.12em] text-muted">{group.title}</h2>
      <div className="flex flex-col gap-0.5">{group.items.map((item) => <NavLink
        key={item.to} to={item.to + search(item.to)} end={"end" in item ? item.end : false} onClick={onNavigate}
        aria-label={item.to === "/projects" && waiting ? `Projects, ${waiting} ${waiting === 1 ? "needs" : "need"} you` : undefined}
        className={({ isActive }) => cn(
          "rr-nav-link rr-focus flex min-h-10 items-center gap-3 rounded-control border-l-[3px] px-3 py-2 text-[.8125rem] transition-colors",
          isActive ? "border-accent-mid bg-white font-semibold text-fg shadow-sm" : "border-transparent text-secondary hover:bg-white/80 hover:text-fg",
        )}
      >
        <item.icon size={17} className="shrink-0" aria-hidden="true" />
        <span>{item.label}</span>
        {item.to === "/projects" && waiting > 0 && <span aria-hidden="true"
          className="ml-auto grid h-5 min-w-5 place-items-center rounded-full bg-accent-mid px-1.5 text-xs font-semibold text-white tabular-nums">{waiting}</span>}
      </NavLink>)}</div>
    </section>)}
  </nav>;
}

function DashboardUpdate() {
  const { pathname } = useLocation();
  const [available, setAvailable] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    checkDashboardUpdate(controller.signal).then(result => {
      if (!controller.signal.aborted) setAvailable(result.available);
    }).catch(() => {
      if (!controller.signal.aborted) setAvailable(false);
    });
    return () => controller.abort();
  }, [pathname]);

  async function update() {
    if (!window.confirm("This updates all RealityRode files to the latest release and reloads this page. " + (hasUnstoredDrafts()
      ? "This browser could not save your Studio edits, so the reload will lose them. Stage or copy them first. Continue anyway?"
      : "Studio keeps your unsaved policy, role and workflow edits in this browser. Save any open Guide first. Continue?"))) return;
    setUpdating(true);
    setError("");
    try {
      await updateDashboard();
      window.location.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed. Try again.");
      setUpdating(false);
    }
  }

  if (!available && !updating) return null;
  return <div className="mx-auto flex max-w-screen-2xl flex-wrap items-center justify-end gap-2 pb-2">
    {error && <span role="alert" className="text-sm text-secondary">{error}</span>}
    <button type="button" disabled={updating} onClick={update}
      className="rr-focus rounded-control bg-accent-mid px-3 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60">
      {updating ? "Updating…" : "Update Dashboard"}
    </button>
  </div>;
}

function ThemeToggle({ besideSearch }: { besideSearch: boolean }) {
  const [theme, setTheme] = useState<Theme>(() => document.documentElement.dataset.theme === "light" ? "light" : "dark");
  const dark = theme === "dark";

  function toggleTheme() {
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    setTheme(next);
    saveTheme(next);
  }

  return <button type="button" aria-label="Dark theme" aria-pressed={dark}
    title={dark ? "Switch to light theme" : "Switch to dark theme"} onClick={toggleTheme}
    className={cn(
      "rr-theme-toggle rr-focus ml-auto inline-flex size-11 shrink-0 items-center justify-center rounded-control border border-border bg-surface text-secondary hover:text-fg",
      besideSearch && "sm:ml-0",
    )}>
    {dark ? <Sun size={19} /> : <Moon size={19} />}
  </button>;
}

export function Shell() {
  const [orgs, setOrgs] = useState<{ id: string; name: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const menu = useRef<HTMLDialogElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const orgId = decodeURIComponent(window.location.pathname.split("/")[2] || "default");
  const location = useLocation();
  const navigate = useNavigate();
  const query = new URLSearchParams(location.search);
  const onWorkflow = location.pathname === "/workflow";
  const onActivity = location.pathname === "/traces";
  const showHeaderSearch = !["/evals", "/projects"].includes(location.pathname);
  const onTrace = location.pathname.startsWith("/traces/");
  const starterPreview = query.has("example") || query.has("team");
  const needsHistory = onActivity || onTrace || (onWorkflow && !starterPreview);
  const snapshot = useWorkflowSnapshot({
    orgId,
    route: onTrace ? "/traces" : location.pathname,
    needsHistory,
    waitForHistory: onActivity || onTrace || (needsHistory && explorerView(query) === "runs"),
    follow: (onWorkflow || onActivity) && !starterPreview,
  });
  const needs = useNeedsYou(orgId, location.pathname === "/projects");
  const [created, setCreated] = useState<TeamGroup[]>([]);
  const stored = snapshot.payload?.teams ?? [];
  const groups = [...stored, ...created.filter(team => !stored.some(item => item.id === team.id))];
  const maps = snapshot.payload?.team_maps ?? {};
  const examples = orgId === "default" ? starters.filter(item => maps[item.id]) : [];
  const selection = teamSelectionFromQuery(query, maps, groups, examples);
  const { scopeQuery, map, preview } = selection;
  const names = useCatalogNames(maps.current, preview ? map : undefined);
  const organizationName = orgs.find(org => org.id === orgId)?.name ?? (orgId === "default" ? "Default" : orgId);
  const scope = { ...selection, snapshot, groups, needs, names, organizationId: orgId, organizationName,
    addTeam: (team: TeamGroup) => setCreated(prev => [...prev.filter(item => item.id !== team.id), team]) };
  const authoring = isAuthoringAvailable();
  const catalog = ["/knowledge", "/studio", "/agents"].includes(location.pathname);
  const changeTeam = (value: string) => {
    if (value === "new") return navigate("/workflow?setup=team");
    const params = new URLSearchParams(value);
    if (location.pathname === "/studio" && query.has("tab")) params.set("tab", query.get("tab")!);
    if ((onWorkflow || location.pathname === "/projects") && query.has("view")) params.set("view", query.get("view")!);
    const keepPage = catalog || ((onActivity || ["/projects", "/settings"].includes(location.pathname)) && !params.has("example"));
    navigate({ pathname: keepPage ? location.pathname : "/workflow", search: params.toString() });
  };
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/orgs", { signal: controller.signal }).then(async (res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const organizations = await res.json();
      if (!Array.isArray(organizations)) throw new Error("Invalid organization list");
      if (!controller.signal.aborted) setOrgs(organizations);
    }).catch(() => {
      if (!controller.signal.aborted) setError("Organization list is unavailable. The current view is still available.");
    });
    return () => controller.abort();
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
    if (next === "+new") {
      if (orgId === "default") navigate("/workflow?setup=organization");
      else window.location.assign("/o/default/workflow?setup=organization");
      return;
    }
    window.location.assign(organizationPath(next, location.pathname));
  };

  return <TeamScopeContext.Provider value={scope}><div className="flex min-h-screen bg-page text-fg">
    <aside className="hidden w-[15.5rem] shrink-0 border-r border-border bg-sidebar md:sticky md:top-0 md:flex md:h-screen md:flex-col md:overflow-y-auto">
      <div className="flex h-[5.25rem] shrink-0 items-center border-b border-border px-5">
        <img src="/reality-rode-logo.png" alt="RealityRode" className="rr-brand-logo-light h-12 max-w-full object-contain object-left" />
        <div className="rr-brand-logo-dark hidden items-center gap-2.5">
          <span aria-hidden="true" className="rr-brand-mark size-9 shrink-0" />
          <span className="text-xl font-semibold tracking-tight">RealityRode</span>
        </div>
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
          <label className="flex min-w-0 max-w-52 flex-1 flex-col gap-0.5">
            <span className="flex items-center gap-1 text-[.6875rem] font-medium text-muted"><Building2 size={13} aria-hidden="true" />Organization</span>
            <select className="rr-focus -ml-1 min-w-0 truncate bg-transparent text-sm font-semibold" aria-label="Organization" value={orgId} onChange={event => changeOrg(event.target.value)}>
              {!orgs.some(org => org.id === orgId) && <option value={orgId}>{organizationName}</option>}
              {orgs.map(org => <option key={org.id} value={org.id}>{org.name}</option>)}
              {authoring && <option value="+new">+ New organization</option>}
            </select>
          </label>
          <label className="flex min-w-0 max-w-56 flex-1 flex-col gap-0.5 border-l border-border pl-3 sm:pl-4">
            <span className="text-[.6875rem] font-medium text-muted">{preview ? "Team · Preview" : "Team"}</span>
            <select aria-label="Team" className="rr-focus -ml-1 min-w-0 truncate bg-transparent text-sm font-semibold" value={scopeQuery} onChange={event => changeTeam(event.target.value)}>
              <option value="">All teams</option>
              {scopeQuery && !map && <option value={scopeQuery}>{snapshot.teamsLoaded ? "Unavailable" : "Loading…"}</option>}
              {groups.map(team => <option key={team.id} value={"group=" + team.id}>{team.name}</option>)}
              {authoring && <option value="new">+ New team</option>}
              {examples.length > 0 && <optgroup label="Starter previews">
                {examples.map(item => <option key={item.id} value={"example=" + item.id}>{item.name}</option>)}
              </optgroup>}
            </select>
          </label>
          {showHeaderSearch && <SearchInput orgId={orgId} />}
          <ThemeToggle besideSearch={showHeaderSearch} />
        </div>
        {authoring && <DashboardUpdate />}
        <BugReportNotice organization={orgId} />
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
      <ErrorBoundary resetKey={location.key}>
        {scopeQuery && (catalog || onWorkflow) && !map
          ? <div role="status" className="p-6 text-sm">{snapshot.catalogError && !snapshot.payload?.team_maps
            ? <>{snapshot.catalogError} <button type="button" className="font-semibold text-accent-mid underline" onClick={snapshot.refresh}>Retry</button></>
            : snapshot.teamsLoaded
            ? <>This team is unavailable in {organizationName}. <button type="button" className="font-semibold text-accent-mid underline" onClick={() => changeTeam("")}>Show all teams</button></>
            : "Loading team…"}</div>
          : map && catalog && (preview || location.pathname !== "/studio")
            ? <TeamLibrary key={scopeQuery} map={map} />
            : <Suspense fallback={<div role="status" className="p-6 text-sm">Loading page…</div>}>
                <Outlet key={onWorkflow ? "workflow" : scopeQuery} />
              </Suspense>}
      </ErrorBoundary>
    </main>
  </div></TeamScopeContext.Provider>;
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
  const {scopeQuery} = useTeamScope();
  useEffect(() => setQuery(""), [orgId]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const params = new URLSearchParams(scopeQuery);
    if (query.trim()) params.set("q", query.trim());
    navigate(`/evals${params.size ? `?${params.toString()}` : ""}`);
  };
  return <form onSubmit={submit} role="search" className="relative ml-auto hidden min-w-0 max-w-sm flex-1 items-center sm:flex">
    <Search size={16} className="pointer-events-none absolute left-3 text-muted" aria-hidden="true" />
    <input aria-label="Find a check" type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search" className="rr-focus h-10 w-full min-w-0 rounded-xl border border-border bg-page py-2 pl-9 pr-3 text-sm placeholder:text-muted" />
    <span className="sr-only">Press Enter to search Quality checks.</span>
  </form>;
}
