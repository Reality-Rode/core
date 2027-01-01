import { useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { readingWords, featureStatus, agoWords, projectName, type Board, type BoardFeature, type SaveChange } from "@/lib/projectBoard";
import { FeatureOptions } from "./MoveDialog";
import { PreviewSection } from "./Previews";
import { buttonClass, fieldClass, linkClass, projectsLink, RenameForm, roleName, StatusMark } from "./shared";
import { TokenUse } from "./TokenUse";
import { useSaving } from "./useBoardActions";
import { useWorkItems } from "./useWorkItems";
import { WorkList } from "./WorkList";

function FeatureEditing({ board, feature, scopeQuery, save }: {
  board: Board;
  feature: BoardFeature;
  scopeQuery: string;
  save: SaveChange;
}) {
  const navigate = useNavigate();
  const [into, setInto] = useState("");
  const [busy, setBusy] = useState("");
  const saving = useSaving();
  const [error, setError] = useState("");
  const target = board.features.some(item => item.id === into && item.id !== feature.id) ? into : "";

  async function run(name: string, change: Parameters<SaveChange>[0], after?: () => void) {
    const control = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setBusy(name);
    setError("");
    const result = await save(change);
    setBusy("");
    if (result.error) setError(result.error);
    else after?.();
    // A disabled button drops focus, so give it back if the button is still there.
    setTimeout(() => { if (control?.isConnected && document.activeElement === document.body) control.focus(); });
  }

  function merge(event: FormEvent) {
    event.preventDefault();
    if (!target) return;
    void run("merge", { action: "merge", feature_id: feature.id, into: target },
      () => navigate(projectsLink(scopeQuery, { feature: target }), { replace: true }));
  }

  return <section aria-label="Change this feature" className="flex flex-col gap-3">
    <div className="flex flex-wrap items-start gap-2">
      <button type="button" className={buttonClass} disabled={saving}
        onClick={() => void run("done", { action: "done", feature_id: feature.id, done: !feature.done_at })}>
        {busy === "done" ? "Saving…" : feature.done_at ? "Mark as not done" : "Mark as done"}
      </button>
      <RenameForm label="Rename feature" name={feature.name} hint="Leave empty to use the default name again."
        onSave={async name => (await save({ action: "rename", feature_id: feature.id, name })).error} />
    </div>
    {board.features.length > 1 && <form onSubmit={merge} className="flex flex-wrap items-end gap-2">
      <label className="flex min-w-0 max-w-md flex-1 basis-56 flex-col gap-1 text-sm font-medium">Merge into another feature
        <select className={fieldClass} value={target} onChange={event => setInto(event.target.value)}>
          <option value="">Choose a feature</option>
          <FeatureOptions board={board} exclude={feature.id} />
        </select>
      </label>
      <button type="submit" className={buttonClass} disabled={!target || saving}>{busy === "merge" ? "Saving…" : "Merge"}</button>
    </form>}
    {feature.merged.length > 0 && <div>
      <h2 className="text-sm font-semibold">Merged into this feature</h2>
      <ul className="mt-1 flex flex-col gap-2">
        {feature.merged.map(item => <li key={item.id} className="flex flex-wrap items-center gap-2 text-sm">
          <span className="min-w-0 break-words">{item.name}</span>
          <button type="button" className={buttonClass} disabled={saving} aria-label={`Undo merge: ${item.name}`}
            onClick={() => void run(item.id, { action: "unmerge", feature_id: item.id })}>
            {busy === item.id ? "Saving…" : "Undo merge"}
          </button>
        </li>)}
      </ul>
    </div>}
    {error && <p role="alert" className="text-sm text-fail">{error}</p>}
  </section>;
}

export function FeatureView({ organization, board, feature, opened, held, now, scopeQuery, save }: {
  organization: string;
  board: Board;
  feature: BoardFeature;
  // The ID the page was opened with. It stays while the feature's own can change, so what is open stays too.
  opened: string;
  // Missing from the latest read only, so what is on screen stays.
  held: boolean;
  now: number;
  scopeQuery: string;
  save: SaveChange | null;
}) {
  const version = useRef(board.version);
  if (!held) version.current = board.version;
  const { items, previews, error, reading, retry } = useWorkItems(organization,
    new URLSearchParams({ feature: opened }).toString(), version.current);
  const status = featureStatus(feature, now);
  const project = board.projects.find(item => item.id === feature.project_id);
  return <div className="flex flex-col gap-5">
    <section aria-label="Status" className="flex flex-col items-start gap-2 text-sm">
      <StatusMark status={status} />
      <p className="text-secondary">{status.time}</p>
      {status.note && <p className="text-secondary">{status.note}</p>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted">Project</dt><dd className="min-w-0 break-words">{project ? projectName(project) : "Unknown project"}</dd>
        <dt className="text-muted">Working role</dt><dd className="min-w-0 break-words">{roleName(feature.role_id)}</dd>
        <dt className="text-muted">Last check</dt><dd>{feature.last_result
          ? `${feature.last_result.outcome === "passed" ? "Passed" : "Failed"}, ${agoWords(feature.last_result.at, now)}`
          : "None recorded"}</dd>
      </dl>
    </section>
    {save && <FeatureEditing board={board} feature={feature} scopeQuery={scopeQuery} save={save} />}
    <TokenUse feature={opened} items={items} noItems={error && !items} />
    {items && <PreviewSection organization={organization} previews={previews} now={now} onChanged={retry} />}
    <section aria-labelledby="recent-work">
      <h2 id="recent-work" className="mb-2 text-sm font-semibold">Recent work</h2>
      {error && <p role="alert" className="mb-2 text-sm text-secondary">The work list could not be read. <button type="button" className={linkClass} onClick={retry}>Retry</button></p>}
      {items ? items.length
        ? <WorkList items={items} board={board} from={feature.id} now={now} scopeQuery={scopeQuery} save={save} />
        : <p className="text-sm text-muted">No sessions or runs are in this feature.</p>
        : !error && <p role="status" className="text-sm text-muted">{reading ? readingWords(reading) : "Reading records…"}</p>}
    </section>
  </div>;
}
