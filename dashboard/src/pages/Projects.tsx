import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Board } from "@/components/projects/Board";
import { FeatureView } from "@/components/projects/FeatureView";
import { NeedsList, ProjectsTabs } from "@/components/projects/NeedsList";
import { linkClass, projectsLink } from "@/components/projects/shared";
import { UnsortedView } from "@/components/projects/UnsortedView";
import { useBoardActions } from "@/components/projects/useBoardActions";
import { EmptyState, Page } from "@/components/shell";
import { isAuthoringAvailable } from "@/lib/api";
import { withWaiting } from "@/lib/needsYou";
import { findFeature, projectName, readingWords, useClock, useProjectBoard, type BoardFilter, type Reading, type SaveChange } from "@/lib/projectBoard";
import { useTeamScope } from "@/lib/teamScope";

const SCOPE = "All teams in this organization";

function Detail({ title, back, children }: { title: string; back: string; children: ReactNode }) {
  const top = useRef<HTMLDivElement>(null);
  useEffect(() => { top.current?.focus(); }, []);
  return <div ref={top} tabIndex={-1} aria-label={title} className="outline-none">
    <Page title={title} lede={SCOPE}>
      <p className="mb-4"><Link to={back} className={`${linkClass} inline-flex min-h-11 items-center text-sm`}>← All projects</Link></p>
      {children}
    </Page>
  </div>;
}

function FirstRead({ reading }: { reading: Reading | null }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 3000);
    return () => clearTimeout(timer);
  }, []);
  return <p role="status" className="text-sm text-muted">
    {reading ? readingWords(reading) : slow ? "Reading your records. The first time can take a minute." : "Reading records…"}
  </p>;
}

export function ProjectsPage() {
  const { organizationId, scopeQuery, needs } = useTeamScope();
  const [params] = useSearchParams();
  const { board: records, error, missing, held, reading, reload: reloadBoard } = useProjectBoard(organizationId);
  const { items: waiting, missing: needsMissing, reload: reloadNeeds } = needs;
  const board = useMemo(() => records && { ...records, features: withWaiting(records.features, waiting) }, [records, waiting]);
  // A move or merge also changes which feature a waiting item belongs to.
  const reload = useCallback(() => {
    if (!needsMissing) void reloadNeeds();
    return reloadBoard();
  }, [needsMissing, reloadNeeds, reloadBoard]);
  const now = useClock();
  const actions = useBoardActions(organizationId, board, reload);
  // Where a feature's work was last moved, in case the move emptied it.
  const movedTo = useRef(new Map<string, string>());
  const featureId = params.get("feature");
  const save: SaveChange | null = isAuthoringAvailable() ? async change => {
    const target = change.action === "move" ? change.feature_id : null;
    if (featureId && target) movedTo.current.set(featureId, target);
    const result = await actions(change);
    if (featureId && change.action === "create" && result.featureId) movedTo.current.set(featureId, result.featureId);
    return result;
  } : null;
  const [filter, setFilter] = useState<BoardFilter>({ query: "", status: "all" });
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const unsortedId = params.get("unsorted");
  const back = projectsLink(scopeQuery);

  const notice = board && error && <p role="status" className="mb-3 text-sm text-secondary">
    Could not refresh. Showing the last records read. {error} <button type="button" className={linkClass} onClick={() => void reload()}>Retry</button>
  </p>;

  if (params.get("view") === "needs") {
    return <Page title="Projects" lede={SCOPE}>
      <ProjectsTabs view="needs" needs={needs} scopeQuery={scopeQuery} />
      <NeedsList needs={needs} now={now} scopeQuery={scopeQuery} />
    </Page>;
  }

  const tabs = <ProjectsTabs view="projects" needs={needs} scopeQuery={scopeQuery} />;
  if (!board) {
    return <Page title="Projects" lede={SCOPE}>
      {tabs}
      {missing ? <EmptyState title="Projects needs the local dashboard"
        hint="This copy has no service that reads records. Start the dashboard on your computer to use this page." />
        : error ? <p role="alert" className="text-sm text-secondary">{error} <button type="button" className={linkClass} onClick={() => void reload()}>Retry</button></p>
        : <FirstRead key={organizationId} reading={reading} />}
    </Page>;
  }

  if (featureId) {
    const listed = findFeature(board.features, featureId);
    const mergedInto = board.features.find(item => item.merged.some(entry => entry.id === featureId));
    // One read without the feature is not enough to drop what the person is doing.
    const kept = listed || mergedInto ? undefined : withWaiting(held, waiting).find(item => item.id === featureId);
    const feature = listed ?? kept;
    const destination = findFeature(board.features, movedTo.current.get(featureId) ?? "");
    return <Detail key={featureId} title={feature?.name ?? "Feature unavailable"} back={back}>
      {notice}
      {feature ? <FeatureView organization={organizationId} board={board} feature={feature} opened={featureId} held={Boolean(kept)} now={now} scopeQuery={scopeQuery} save={save} />
        : mergedInto ? <p className="text-sm">This feature was merged into <Link className={linkClass} to={projectsLink(scopeQuery, { feature: mergedInto.id })}>{mergedInto.name}</Link>.</p>
        : <p className="text-sm text-secondary">This feature is no longer on the board.
          {destination && <> Work from it was moved to <Link className={linkClass} to={projectsLink(scopeQuery, { feature: destination.id })}>{destination.name}</Link>.</>}</p>}
    </Detail>;
  }

  if (unsortedId) {
    const project = board.projects.find(item => item.id === unsortedId);
    return <Detail key={unsortedId} title={project ? `Unsorted in ${projectName(project)}` : "Project unavailable"} back={back}>
      {notice}
      {project ? <UnsortedView organization={organizationId} board={board} project={project} now={now} scopeQuery={scopeQuery} save={save} />
        : <p className="text-sm text-secondary">This project is no longer on the board.</p>}
    </Detail>;
  }

  return <Page title="Projects" lede={SCOPE}>
    {tabs}
    {notice}
    <Board organization={organizationId} board={board} now={now} scopeQuery={scopeQuery} filter={filter} onFilter={setFilter} save={save}
      expanded={expanded} onExpand={project => setExpanded(current => new Set(current).add(project))} />
  </Page>;
}
