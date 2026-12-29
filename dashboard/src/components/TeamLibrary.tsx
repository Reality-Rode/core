import { PolicyAssignments } from "@/components/PolicyAssignments";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { BookOpen, GitBranch, Users } from "./icons";
import { displayName, rolePolicies, type TeamMap } from "@/lib/teamMap";
import { useTeamScope } from "@/lib/teamScope";
import { ChipList } from "./ui";
import { isAuthoringAvailable } from "@/lib/api";

const tabs = [
  ["workflows", "Workflows", GitBranch],
  ["roles", "Roles", Users],
  ["policies", "Policies", BookOpen],
] as const;

export function TeamLibrary({map}: {map: TeamMap}) {
  const {scopeQuery, label, preview, organizationName} = useTeamScope();
  const {pathname} = useLocation();
  const [query] = useSearchParams();
  const current = tabs.find(([id]) => id === query.get("tab"))?.[0] ??
    (pathname === "/knowledge" ? "policies" : pathname === "/studio" ? "workflows" : "roles");
  const root = pathname + "?" + scopeQuery;
  const workflow = "/workflow?" + scopeQuery;
  const link = "rr-focus font-medium text-accent-mid hover:underline";
  const card = "min-w-0 rounded-xl border border-border bg-surface p-4 [overflow-wrap:anywhere]";
  const policyNames = (ids: string[]) => ids.map(id => map.policies.find(policy => policy.id === id)?.name || displayName(id)).join(", ") || "None required";
  return <div className="mx-auto max-w-screen-2xl px-4 py-6 sm:px-6 md:p-8">
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <p className="text-xs font-medium text-secondary">{preview ? "Starter template · Read-only preview" : organizationName + " · Team"}</p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">{label}</h1>
      </div>
      <div className="flex flex-wrap items-center gap-4 text-sm">
        <Link className={link} to={workflow}>View team map</Link>
        {isAuthoringAvailable() && <Link className="rr-focus rounded-control bg-accent px-3 py-2 font-semibold text-white"
          to={preview ? workflow + "&setup=organization" : "/studio?" + scopeQuery + "&tab=" + current}>
          {preview ? "Use this starter" : "Open in Studio"}
        </Link>}
      </div>
    </header>
    <nav aria-label="Team definitions" className="my-5 flex flex-wrap gap-x-4 border-b border-border">
      {tabs.map(([id, title, Icon]) => <Link key={id} to={root + "&tab=" + id} aria-current={current === id ? "page" : undefined}
        className={"rr-focus flex items-center gap-1.5 border-b-2 py-3 text-sm font-medium " +
          (current === id ? "border-accent text-accent-mid" : "border-transparent text-secondary hover:text-fg")}>
        <Icon size={16} />{title} <span className="num">{map[id].length}</span>
      </Link>)}
    </nav>
    {!map[current].length && <p className="text-sm text-secondary">No {current} in this team.</p>}
    <div className="grid gap-3 lg:grid-cols-2">
      {current === "roles" && map.roles.map(role => {
        const policies = rolePolicies(role, map.workflows);
        return <article className={card} key={role.id}>
          <h2 className="font-semibold">{displayName(role.id)}</h2>
          <p className="mt-2 text-sm leading-relaxed text-secondary">{role.responsibility}</p>
          <p className="mt-3 text-xs text-secondary"><strong>Policies</strong> · {policyNames(policies)}</p>
          <div className="mt-3 flex flex-wrap gap-3 text-xs">{map.workflows.filter(flow => flow.steps.some(step => step.role === role.id)).map(flow =>
            <Link key={flow.id} className={link} to={workflow + "&flow=" + encodeURIComponent(flow.id) + "&role=" + encodeURIComponent(role.id)}>{displayName(flow.id)} →</Link>)}</div>
        </article>;
      })}
      {current === "policies" && map.policies.map(policy => {
        return <article className={card} key={policy.id}>
          <h2 className="font-semibold">{policy.name || displayName(policy.id)}</h2>
          <p className="mt-2 text-sm leading-relaxed text-secondary">{policy.description || policy.summary}</p>
          {policy.tags?.length ? <div className="mt-2"><ChipList items={policy.tags} limit={6} /></div> : null}
          <PolicyAssignments map={map} id={policy.id} />
        </article>;
      })}
      {current === "workflows" && map.workflows.map(flow => <article className={card} key={flow.id}>
        <h2 className="font-semibold"><Link className={link} to={workflow + "&view=flow&flow=" + encodeURIComponent(flow.id)}>{displayName(flow.id)} →</Link></h2>
        {flow.preview_only && <p className="mt-1 text-xs text-secondary">Example only · Excluded from installation</p>}
        <ol className="mt-3 grid gap-2 text-sm">{flow.steps.map((step, index) => <li key={step.id}>
          <span className="num mr-2 text-xs text-muted">{index + 1}</span>{displayName(step.role)}
        </li>)}</ol>
      </article>)}
    </div>
  </div>;
}
