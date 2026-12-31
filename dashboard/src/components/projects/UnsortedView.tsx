import { readingWords, type Board, type BoardProject, type SaveChange } from "@/lib/projectBoard";
import { PreviewSection } from "./Previews";
import { linkClass } from "./shared";
import { useWorkItems } from "./useWorkItems";
import { WorkList } from "./WorkList";

export function UnsortedView({ organization, board, project, now, scopeQuery, save }: {
  organization: string;
  board: Board;
  project: BoardProject;
  now: number;
  scopeQuery: string;
  save: SaveChange | null;
}) {
  const { items, previews, error, reading, retry } = useWorkItems(organization,
    new URLSearchParams({ unsorted: project.id }).toString(), board.version);
  return <>
    {error && <p role="alert" className="mb-2 text-sm text-secondary">The work list could not be read. <button type="button" className={linkClass} onClick={retry}>Retry</button></p>}
    {items ? <>
      <div className="mb-5"><PreviewSection organization={organization} previews={previews} now={now} onChanged={retry} /></div>
      <WorkList items={items} board={board} now={now} scopeQuery={scopeQuery} save={save} />
      {!items.length && <p className="mt-2 text-sm text-muted">Nothing is left unsorted in this project.</p>}
    </> : !error && <p role="status" className="text-sm text-muted">{reading ? readingWords(reading) : "Reading records…"}</p>}
  </>;
}
