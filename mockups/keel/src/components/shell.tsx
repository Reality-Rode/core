import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import {
  Bell,
  Boxes,
  Crosshair,
  Gauge,
  Library,
  ListChecks,
  ListTree,
  Menu,
  PanelLeft,
  Search,
  Settings,
  X,
} from "lucide-react";
import { alerts, agents, documents, SILENT_OPEN, allRuns } from "@/lib/data";
import { cn } from "@/lib/cn";
import { useUi, type Density } from "@/lib/store";

const NAV = [
  {
    label: "Operate",
    items: [
      { to: "/", label: "Overview", icon: Gauge },
      { to: "/agents", label: "Agents", icon: Boxes },
      { to: "/traces", label: "Traces", icon: ListTree, count: true },
    ],
  },
  {
    label: "System",
    items: [
      { to: "/knowledge", label: "Knowledge", icon: Library },
      { to: "/evals", label: "Evals", icon: ListChecks },
    ],
  },
  {
    label: "Proof",
    items: [{ to: "/correlation", label: "Correlation", icon: Crosshair }],
  },
] as const;

type Dest = "/" | "/agents" | "/traces" | "/knowledge" | "/evals" | "/correlation" | "/settings";

type Hit =
  | { kind: "screen"; label: string; hint: string; to: Dest }
  | { kind: "agent"; label: string; hint: string; id: string }
  | { kind: "trace"; label: string; hint: string; id: string }
  | { kind: "doc"; label: string; hint: string; id: string };

function Mark() {
  return (
    <svg viewBox="0 0 32 32" className="size-6 shrink-0" aria-hidden>
      <rect width="32" height="32" rx="6" fill="var(--color-accent)" />
      <path fill="var(--color-accent-fg)" d="M8.5 7h3.1l5.7 8.4L11.6 25H8.5l5.6-9.2L8.5 7z" />
      <path fill="var(--color-accent-fg)" d="M16.8 14.6H23.5v2.8H16.8z" />
    </svg>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const hydrate = useUi((s) => s.hydrate);
  const collapsed = useUi((s) => s.collapsed);
  const toggleCollapsed = useUi((s) => s.toggleCollapsed);
  const mobileOpen = useUi((s) => s.mobileOpen);
  const setMobileOpen = useUi((s) => s.setMobileOpen);
  const paletteOpen = useUi((s) => s.paletteOpen);
  const setPaletteOpen = useUi((s) => s.setPaletteOpen);
  const workspace = useUi((s) => s.workspace);

  useEffect(() => {
    hydrate();
  }, [hydrate]);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname, setMobileOpen]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen(!useUi.getState().paletteOpen);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setPaletteOpen]);

  const showLabels = !collapsed || mobileOpen;

  return (
    <div className="flex h-dvh overflow-hidden bg-page text-fg">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:bg-surface focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      {mobileOpen ? (
        <button
          type="button"
          aria-label="Close navigation"
          className="scrim fixed inset-0 z-30 md:hidden"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}
      <aside
        className={cn(
          "sidebar fixed inset-y-0 left-0 z-40 flex shrink-0 flex-col bg-sidebar md:static",
          mobileOpen ? "translate-x-0" : "-translate-x-full md:translate-x-0",
        )}
        data-collapsed={collapsed ? "true" : "false"}
      >
        <div className="flex h-14 items-center gap-2 px-3">
          <Mark />
          {showLabels ? (
            <div className="min-w-0">
              <p className="text-sm font-medium tracking-tight">Keel</p>
              <p className="truncate text-kicker text-muted">Northwind</p>
            </div>
          ) : null}
          <button
            type="button"
            className="ml-auto inline-flex size-9 items-center justify-center md:hidden"
            aria-label="Close navigation"
            onClick={() => setMobileOpen(false)}
          >
            <X className="size-4" />
          </button>
        </div>
        <nav className="flex-1 overflow-y-auto px-2" aria-label="Primary">
          {NAV.map((group) => (
            <div key={group.label} className="mb-4">
              {showLabels ? (
                <p className="px-2 pt-2 pb-1 text-kicker font-medium tracking-wide text-secondary uppercase">
                  {group.label}
                </p>
              ) : (
                <div className="h-3" />
              )}
              <ul>
                {group.items.map((item) => {
                  const active = pathname === item.to;
                  const Icon = item.icon;
                  return (
                    <li key={item.to}>
                      <Link
                        to={item.to}
                        aria-current={active ? "page" : undefined}
                        title={showLabels ? undefined : item.label}
                        className={cn(
                          "flex h-9 items-center gap-2 rounded-control px-2 text-sm font-medium",
                          active ? "bg-accent-tint text-accent" : "text-fg hover:bg-page",
                          !showLabels && "justify-center",
                        )}
                      >
                        <Icon className="size-4 shrink-0" aria-hidden />
                        {showLabels ? <span className="truncate">{item.label}</span> : null}
                        {showLabels && "count" in item && item.count ? (
                          <span className="num ml-auto text-kicker text-fail">{SILENT_OPEN}</span>
                        ) : null}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>
        <div className="px-2 pb-3">
          <div className="mx-2 mb-2 border-t border-border" />
          <Link
            to="/settings"
            aria-current={pathname === "/settings" ? "page" : undefined}
            title={showLabels ? undefined : "Settings"}
            className={cn(
              "flex h-9 items-center gap-2 rounded-control px-2 text-sm font-medium",
              pathname === "/settings" ? "bg-accent-tint text-accent" : "text-fg hover:bg-page",
              !showLabels && "justify-center",
            )}
          >
            <Settings className="size-4 shrink-0" aria-hidden />
            {showLabels ? "Settings" : null}
          </Link>
          {showLabels ? (
            <label className="mt-3 block px-2 md:hidden">
              <span className="text-kicker tracking-wide text-muted uppercase">Workspace</span>
              <WorkspaceSelect />
            </label>
          ) : null}
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-surface px-3 md:px-4">
          <button
            type="button"
            className="inline-flex size-9 items-center justify-center md:hidden"
            aria-label="Open navigation"
            onClick={() => setMobileOpen(true)}
          >
            <Menu className="size-4" />
          </button>
          <button
            type="button"
            className="hidden size-9 items-center justify-center md:inline-flex"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={toggleCollapsed}
          >
            <PanelLeft className="size-4" />
          </button>
          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            className="flex h-9 min-w-0 flex-1 items-center gap-2 rounded-control border border-border bg-page px-3 text-left text-sm text-muted md:max-w-md"
          >
            <Search className="size-4 shrink-0" aria-hidden />
            <span className="truncate">Search agents, traces, rules</span>
            <span className="num ml-auto hidden text-kicker md:inline">⌘K</span>
          </button>
          <div className="ml-auto hidden items-center gap-2 md:flex">
            <WorkspaceSelect />
            <DensityToggle />
          </div>
          <Alerts />
          <span className="inline-flex size-8 items-center justify-center bg-accent-tint text-kicker font-medium text-accent" title="Maya Chen · Reliability">
            MC
          </span>
        </header>
        {workspace === "staging" ? (
          <p className="shrink-0 border-b border-warn bg-warn-tint px-4 py-2 text-sm text-warn">
            Staging replay. Figures on Overview are synthetic and do not gate production.
          </p>
        ) : null}
        <main id="content" className="min-h-0 flex-1 overflow-y-auto">
          {children}
        </main>
      </div>
      {paletteOpen ? <CommandPalette onClose={() => setPaletteOpen(false)} /> : null}
    </div>
  );
}

function WorkspaceSelect() {
  const workspace = useUi((s) => s.workspace);
  const setWorkspace = useUi((s) => s.setWorkspace);
  return (
    <select
      aria-label="Workspace"
      className="h-9 max-w-48 rounded-control border border-border bg-surface px-2 text-sm"
      value={workspace}
      onChange={(event) => setWorkspace(event.target.value as "production" | "staging")}
    >
      <option value="production">Northwind · Production</option>
      <option value="staging">Northwind · Staging</option>
    </select>
  );
}

function DensityToggle() {
  const density = useUi((s) => s.density);
  const setDensity = useUi((s) => s.setDensity);
  const options: { id: Density; label: string }[] = [
    { id: "comfortable", label: "Comfort" },
    { id: "compact", label: "Compact" },
  ];
  return (
    <div role="group" aria-label="Density" className="inline-flex h-9 overflow-hidden rounded-control border border-border">
      {options.map((opt) => (
        <button
          key={opt.id}
          type="button"
          aria-pressed={density === opt.id}
          onClick={() => setDensity(opt.id)}
          className={cn(
            "px-2.5 text-sm font-medium",
            density === opt.id ? "bg-accent-tint text-accent" : "text-secondary hover:bg-page",
          )}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

function Alerts() {
  const [open, setOpen] = useState(false);
  const notices = useUi((s) => s.notices);
  const items = alerts.filter((alert) => notices[alert.pref]);
  return (
    <div className="relative">
      {open ? (
        <button type="button" aria-label="Close alerts" className="fixed inset-0 z-30 cursor-default" onClick={() => setOpen(false)} />
      ) : null}
      <button
        type="button"
        aria-expanded={open}
        aria-label={`Alerts, ${items.length} open`}
        className="relative inline-flex size-9 items-center justify-center"
        onClick={() => setOpen((value) => !value)}
      >
        <Bell className="size-4" />
        {items.length > 0 ? (
          <span className="num absolute top-1 right-1 text-kicker text-fail">{items.length}</span>
        ) : null}
      </button>
      {open ? (
        <div className="menu-pop absolute right-0 z-40 mt-1 border border-border bg-surface shadow-float">
          <p className="border-b border-border px-3 py-2 text-kicker tracking-wide text-muted uppercase">Alerts</p>
          {items.length === 0 ? (
            <p className="px-3 py-4 text-sm text-secondary">No open alerts.</p>
          ) : (
            <ul>
              {items.map((alert) => (
                <li key={alert.id} className="border-b border-border last:border-b-0">
                  <AlertLink alert={alert} onDone={() => setOpen(false)} />
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}

function AlertLink({
  alert,
  onDone,
}: {
  alert: (typeof alerts)[number];
  onDone: () => void;
}) {
  const className = "block px-3 py-2.5 hover:bg-page";
  const body = (
    <>
      <span className={cn("block text-sm font-medium", alert.tone === "fail" ? "text-fail" : "text-warn")}>
        {alert.title}
      </span>
      <span className="mt-0.5 block text-xs text-secondary">
        {alert.detail} · {alert.age}
      </span>
    </>
  );
  if (alert.href === "/traces") {
    return (
      <Link to="/traces" search={{ id: alert.search.id }} className={className} onClick={onDone}>
        {body}
      </Link>
    );
  }
  if (alert.href === "/knowledge") {
    return (
      <Link to="/knowledge" search={{ doc: alert.search.doc }} className={className} onClick={onDone}>
        {body}
      </Link>
    );
  }
  return (
    <Link to="/evals" className={className} onClick={onDone}>
      {body}
    </Link>
  );
}

function CommandPalette({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);

  const hits = useMemo(() => {
    const q = query.trim().toLowerCase();
    const screens: Hit[] = [
      { kind: "screen", label: "Overview", hint: "Operate", to: "/" },
      { kind: "screen", label: "Agents", hint: "Operate", to: "/agents" },
      { kind: "screen", label: "Traces", hint: "Operate", to: "/traces" },
      { kind: "screen", label: "Knowledge", hint: "System", to: "/knowledge" },
      { kind: "screen", label: "Evals", hint: "System", to: "/evals" },
      { kind: "screen", label: "Correlation", hint: "Proof", to: "/correlation" },
      { kind: "screen", label: "Settings", hint: "Workspace", to: "/settings" },
    ];
    const agentHits: Hit[] = agents.map((agent) => ({
      kind: "agent",
      label: agent.name,
      hint: `${agent.team} · ${agent.framework}`,
      id: agent.id,
    }));
    const traceHits: Hit[] = allRuns().map(({ item, agent }) => ({
      kind: "trace",
      label: item.title,
      hint: `${item.id} · ${agent.name}${item.silent ? " · silent" : ""}`,
      id: item.id,
    }));
    const docHits: Hit[] = documents.map((doc) => ({
      kind: "doc",
      label: doc.title,
      hint: doc.id,
      id: doc.id,
    }));
    const all = [...screens, ...agentHits, ...traceHits, ...docHits];
    if (!q) return all.slice(0, 12);
    return all.filter((hit) => `${hit.label} ${hit.hint}`.toLowerCase().includes(q)).slice(0, 16);
  }, [query]);

  useEffect(() => setCursor(0), [query]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function go(hit: Hit) {
    onClose();
    if (hit.kind === "screen") {
      if (hit.to === "/") navigate({ to: "/" });
      else if (hit.to === "/agents") navigate({ to: "/agents" });
      else if (hit.to === "/traces") navigate({ to: "/traces" });
      else if (hit.to === "/knowledge") navigate({ to: "/knowledge" });
      else if (hit.to === "/evals") navigate({ to: "/evals" });
      else if (hit.to === "/correlation") navigate({ to: "/correlation" });
      else navigate({ to: "/settings" });
      return;
    }
    if (hit.kind === "agent") navigate({ to: "/agents", search: { id: hit.id } });
    else if (hit.kind === "trace") navigate({ to: "/traces", search: { id: hit.id } });
    else navigate({ to: "/knowledge", search: { doc: hit.id } });
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-24">
      <button type="button" aria-label="Close search" className="scrim absolute inset-0" onClick={onClose} />
      <div
        role="dialog"
        aria-label="Search"
        className="relative z-10 w-full max-w-lg border border-border bg-surface shadow-float"
      >
        <input
          autoFocus
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Agents, traces, rules, screens"
          className="h-12 w-full border-b border-border bg-surface px-3 text-sm outline-none"
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              setCursor((index) => Math.min(hits.length - 1, index + 1));
            } else if (event.key === "ArrowUp") {
              event.preventDefault();
              setCursor((index) => Math.max(0, index - 1));
            } else if (event.key === "Enter" && hits[cursor]) {
              event.preventDefault();
              go(hits[cursor]);
            }
          }}
        />
        <ul className="max-h-80 overflow-y-auto py-1">
          {hits.length === 0 ? (
            <li className="px-3 py-4 text-sm text-secondary">Nothing matches.</li>
          ) : (
            hits.map((hit, index) => (
              <li key={`${hit.kind}-${hit.label}-${hit.hint}`}>
                <button
                  type="button"
                  className={cn(
                    "flex w-full items-baseline justify-between gap-3 px-3 py-2 text-left",
                    index === cursor ? "bg-accent-tint" : "hover:bg-page",
                  )}
                  onMouseEnter={() => setCursor(index)}
                  onClick={() => go(hit)}
                >
                  <span className="truncate text-sm">{hit.label}</span>
                  <span className="num shrink-0 text-kicker text-muted">{hit.hint}</span>
                </button>
              </li>
            ))
          )}
        </ul>
      </div>
    </div>
  );
}
