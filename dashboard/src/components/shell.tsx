import { useEffect, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  Boxes,
  ClipboardCheck,
  Crosshair,
  FlaskConical,
  Gauge,
  GitBranch,
  Library,
  ListTree,
  Search,
  Settings,
  Sparkles,
} from "@/components/icons";
import { cn } from "@/lib/cn";

const NAV = [
  { to: "/", label: "Overview", icon: Gauge, end: true },
  { to: "/agents", label: "Agents", icon: Boxes },
  { to: "/traces", label: "Traces", icon: ListTree },
  { to: "/knowledge", label: "Company notes", icon: Library },
  { to: "/workflow", label: "Workflow", icon: GitBranch },
  { to: "/studio", label: "Studio", icon: Sparkles },
  { to: "/experiments", label: "Experiments", icon: FlaskConical },
  { to: "/economics", label: "Economics", icon: Gauge },
  { to: "/evals", label: "Evals", icon: ClipboardCheck },
  { to: "/correlation", label: "Correlation", icon: Crosshair },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Shell() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [orgs, setOrgs] = useState<{ id: string; name: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const orgId = decodeURIComponent(window.location.pathname.split("/")[2] || "default");
  useEffect(() => {
    fetch("/api/orgs").then(async (res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setOrgs(await res.json());
    }).catch((err) => setError(String(err)));
  }, []);
  return (
    <div className="flex min-h-screen bg-page text-fg">
      <aside className="hidden w-56 shrink-0 border-r border-border bg-sidebar md:sticky md:top-0 md:flex md:h-screen md:flex-col md:overflow-y-auto">
        <div className="flex shrink-0 items-center justify-center border-b border-border px-4 py-3">
          <img src="/reality-rode-logo.png" alt="RealityRode" className="size-28 max-w-full object-contain" />
        </div>
        <nav className="flex flex-col gap-0.5 px-2 py-3">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2 rounded-control px-3 py-2 text-sm",
                  isActive
                    ? "bg-accent-tint font-medium text-accent-mid"
                    : "text-secondary hover:bg-surface",
                )
              }
            >
              <item.icon size={16} className="shrink-0" />
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="min-w-0 flex-1">
        <div className="sticky top-0 z-20 flex min-h-14 flex-wrap items-center py-2 sm:flex-nowrap gap-3 border-b border-border bg-surface/95 px-3 backdrop-blur-sm sm:gap-4 sm:px-6">
          <img src="/reality-rode-mark.png" alt="RealityRode" className="size-9 shrink-0 object-contain md:hidden" />
          <label className="min-w-0 max-w-[calc(100%-3rem)] text-sm sm:max-w-[40%]"><span className="sr-only lg:not-sr-only">Organization </span>
            <select className="max-w-full" aria-label="Organization" value={orgId} onChange={(event) => {
              const suffix = window.location.pathname.replace(/^\/o\/[^/]+/, "");
              window.location.assign(`/o/${encodeURIComponent(event.target.value)}${suffix}${window.location.search}${window.location.hash}`);
            }}>
              {!orgs.some((org) => org.id === orgId) && <option value={orgId}>{orgId}</option>}
              {orgs.map((org) => <option key={org.id} value={org.id}>{org.name}</option>)}
            </select>
          </label>
          {error && <span role="alert">Unable to load organizations: {error}</span>}
          <SearchInput />
        </div>
        <nav aria-label="Mobile dashboard" className="border-b border-border bg-surface px-4 py-2 md:hidden">
          <select aria-label="Dashboard page" className="w-full rounded-control border border-border bg-page px-3 py-2 text-sm"
            value={NAV.find(({ to }) => pathname === to || pathname.startsWith(to + "/"))?.to ?? "/"}
            onChange={(event) => navigate(event.target.value)}>
            {NAV.map(({ to, label }) => <option key={to} value={to}>{label}</option>)}
          </select>
        </nav>
        <Outlet />
      </main>
    </div>
  );
}

export function ErrorBanner({
  message,
  title = "Data load error",
}: {
  message: string | null | undefined;
  title?: string;
}) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className="mb-4 flex items-start gap-2.5 rounded-control border border-fail/30 bg-fail-tint px-4 py-3 text-sm text-fail"
    >
      <AlertTriangle className="mt-0.5 shrink-0" size={16} />
      <div className="min-w-0">
        <p className="font-medium">{title}</p>
        <p className="mt-0.5 text-xs">{message}</p>
      </div>
    </div>
  );
}

export function EmptyState({ title, hint }: { title: string; hint: string }) {
  return (
    <div className="rounded-control border border-dashed border-border bg-surface px-6 py-12 text-center">
      <p className="text-sm font-medium">{title}</p>
      <p className="mt-2 text-sm text-muted">{hint}</p>
    </div>
  );
}

export function Page({ title, lede, children }: { title: string; lede?: string; children: ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-screen-2xl px-6 py-6 md:px-8 md:py-8">
      <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
      {lede ? <p className="mt-1 max-w-2xl text-sm text-secondary">{lede}</p> : null}
      <div className="mt-6">{children}</div>
    </div>
  );
}

function SearchInput() {
  const navigate = useNavigate();
  return (
    <div className="relative flex min-w-0 flex-1 basis-40 items-center sm:basis-auto sm:max-w-64">
      <Search size={14} className="pointer-events-none absolute left-2.5 text-muted" />
      <input
        type="text"
        placeholder="Search evals…"
        className="w-full min-w-0 rounded-control border border-border bg-page py-1.5 pr-3 pl-8 text-sm"
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            const q = (e.target as HTMLInputElement).value.trim();
            if (q) navigate("/evals?q=" + encodeURIComponent(q));
          }
        }}
      />
    </div>
  );
}
