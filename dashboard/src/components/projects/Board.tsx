import { useRef } from "react";
import { Link } from "react-router-dom";
import { EmptyState } from "@/components/shell";
import {
  agoWords, featureStatus, FEATURE_LIMIT, groupBoard, resultWords,
  projectName, type Board as BoardData, type BoardFeature, type BoardFilter, type ProjectGroup, type SaveChange, type StatusKey,
} from "@/lib/projectBoard";
import { featureTitles, workCount } from "@/lib/featureUse";
import { mediaCount } from "@/lib/showcase";
import { Cover } from "./Previews";
import { buttonClass, fieldClass, linkClass, projectsLink, RenameForm, roleName, StatusMark } from "./shared";

function FeatureCard({ organization, feature, title, now, to }: { title: string; organization: string; feature: BoardFeature; now: number; to: string }) {
  const status = featureStatus(feature, now);
  return <li className="min-w-0">
    <Link to={to} className="rr-focus flex h-full items-start gap-3 rounded-control border border-border bg-surface p-4 hover:border-border-strong">
      <span className="flex min-w-0 flex-1 flex-col items-start gap-2">
        <span className="max-w-full break-words font-semibold">{title}</span>
        <StatusMark status={status} />
        <span className="text-sm text-secondary">{status.time}</span>
        {status.note && <span className="text-sm text-secondary">{status.note}</span>}
        <span className="text-xs text-muted">
          {workCount(feature.sessions, feature.managed_runs)}
          {` · ${resultWords(feature.last_result)} · Working role: ${roleName(feature.role_id)}`}
          {Boolean(feature.previews) && ` · ${mediaCount(feature.previews!)}`}
        </span>
      </span>
      <Cover organization={organization} cover={feature.cover} />
    </Link>
  </li>;
}

function ProjectSection({ organization, group, now, scopeQuery, expanded, onExpand, save }: {
  organization: string;
  group: ProjectGroup;
  now: number;
  scopeQuery: string;
  expanded: boolean;
  onExpand: () => void;
  save: SaveChange | null;
}) {
  const { project, features } = group;
  const shown = expanded ? features : features.slice(0, FEATURE_LIMIT);
  const titles = featureTitles(shown);
  const headingId = `project-${project.id}`;
  const list = useRef<HTMLUListElement>(null);
  function showAll() {
    onExpand();
    // Keep keyboard users where the new cards begin once this button is gone.
    setTimeout(() => list.current?.querySelectorAll("a")[FEATURE_LIMIT]?.focus());
  }
  return <section aria-labelledby={headingId} className="min-w-0">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 id={headingId} className="min-w-0 break-words text-lg font-semibold">{projectName(project)}</h2>
      {save && <RenameForm label="Rename project" name={project.name} title={projectName(project)}
        hint="Leave empty to use the folder name again."
        onSave={async name => (await save({ action: "rename_project", project_id: project.id, name })).error} />}
    </div>
    {shown.length > 0 && <ul ref={list} className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {shown.map(feature => <FeatureCard title={titles.get(feature.id) ?? feature.name} key={feature.id} organization={organization} feature={feature} now={now}
        to={projectsLink(scopeQuery, { feature: feature.id })} />)}
    </ul>}
    {shown.length < features.length && <button type="button" className={`${buttonClass} mt-3`} onClick={showAll}>
      Show all {features.length}
    </button>}
    {group.showUnsorted && <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-control border border-dashed border-border-strong px-4 py-2">
      <Link to={projectsLink(scopeQuery, { unsorted: project.id })} className={`${linkClass} inline-flex min-h-11 items-center`}>
        Unsorted ({project.unsorted})<span className="sr-only"> in {projectName(project)}</span>
      </Link>
      <span className="text-xs text-muted">Not in a feature yet · last activity {agoWords(project.unsorted_last_activity, now)}
        {Boolean(project.unsorted_previews) && ` · ${mediaCount(project.unsorted_previews!)}`}</span>
    </div>}
  </section>;
}

const filters: { value: StatusKey | "all"; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "needs", label: "Needs you" },
  { value: "attention", label: "Needs attention" },
  { value: "active", label: "Active" },
  { value: "quiet", label: "Quiet" },
  { value: "done", label: "Done" },
];

export function Board({ organization, board, now, scopeQuery, filter, onFilter, expanded, onExpand, save }: {
  organization: string;
  board: BoardData;
  now: number;
  scopeQuery: string;
  filter: BoardFilter;
  onFilter: (filter: BoardFilter) => void;
  expanded: ReadonlySet<string>;
  onExpand: (project: string) => void;
  save: SaveChange | null;
}) {
  if (!board.features.length && !board.projects.some(project => project.unsorted > 0)) {
    return <EmptyState title="No work recorded yet"
      hint="Projects and features appear here after sessions or runs are recorded in this organization." />;
  }
  const groups = groupBoard(board, now, filter);
  return <>
    <div className="flex flex-wrap gap-3">
      <label className="flex min-w-0 flex-1 basis-56 flex-col gap-1 text-xs font-medium text-muted">Search by name
        <input type="search" className={fieldClass} value={filter.query}
          onChange={event => onFilter({ ...filter, query: event.target.value })} />
      </label>
      <label className="flex min-w-0 basis-44 flex-col gap-1 text-xs font-medium text-muted">Status
        <select className={fieldClass} value={filter.status}
          onChange={event => onFilter({ ...filter, status: event.target.value as BoardFilter["status"] })}>
          {filters.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
      </label>
    </div>
    {groups.length === 0
      ? <div className="mt-5">
        <EmptyState title="Nothing matches" hint="Try another name or status." />
        <button type="button" className={`${buttonClass} mt-3`} onClick={() => onFilter({ query: "", status: "all" })}>Clear search and status</button>
      </div>
      : <div className="mt-6 flex flex-col gap-8">
        {groups.map(group => <ProjectSection key={group.project.id} organization={organization} group={group} now={now} scopeQuery={scopeQuery}
          expanded={expanded.has(group.project.id)} onExpand={() => onExpand(group.project.id)} save={save} />)}
      </div>}
  </>;
}
