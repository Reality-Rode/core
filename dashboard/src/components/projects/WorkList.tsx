import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { definitionName, timeLabel } from "@/lib/displayNames";
import { agoWords, countWords, MAX_MOVE, resultWords, type Board, type WorkItem } from "@/lib/projectBoard";
import { MoveDialog } from "./MoveDialog";
import { buttonClass, linkClass, primaryClass, projectsLink, roleName } from "./shared";
import type { SaveChange } from "./useBoardActions";

const FIRST = 50;
const providers: Record<string, string> = { anthropic: "Claude", openai: "Codex" };

function recordLink(item: WorkItem) {
  const id = item.kind === "managed_run" ? item.run_id : item.session_id;
  if (!id) return null;
  const key = item.kind === "managed_run" ? "run" : "session";
  return `/workflow?${new URLSearchParams({ view: "runs", [key]: id })}`;
}

export function WorkList({ items, board, from, now, scopeQuery, save }: {
  items: WorkItem[];
  board: Board;
  from?: string;
  now: number;
  scopeQuery: string;
  save: SaveChange | null;
}) {
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [moving, setMoving] = useState(false);
  const [moved, setMoved] = useState<{ count: number; featureId?: string } | null>(null);
  const [all, setAll] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const shown = all ? items : items.slice(0, FIRST);
  // Items that left the list since they were ticked are dropped.
  const keys = items.filter(item => selected.has(item.key)).map(item => item.key);
  const tooMany = keys.length > MAX_MOVE;

  const toggle = (key: string) => setSelected(current => {
    const next = new Set(current);
    if (!next.delete(key)) next.add(key);
    return next;
  });

  return <div ref={list} tabIndex={-1} className="rr-focus">
    <p role="status" className="text-sm text-secondary">
      {moved && <>Moved {countWords(moved.count, "item")}. {moved.featureId && moved.featureId !== from
        && <Link className={linkClass} to={projectsLink(scopeQuery, { feature: moved.featureId })}>Open the feature</Link>}</>}
    </p>
    {save && items.length > 0 && <div className="my-2 flex flex-wrap items-center gap-2">
      <button type="button" className={buttonClass}
        onClick={() => setSelected(keys.length ? new Set() : new Set(shown.slice(0, MAX_MOVE).map(item => item.key)))}>
        {keys.length ? "Clear selection" : "Select all shown"}
      </button>
      <button type="button" className={primaryClass} disabled={!keys.length || tooMany} onClick={() => setMoving(true)}>
        Move selected{keys.length ? ` (${keys.length})` : ""}
      </button>
      {tooMany && <span className="text-sm text-secondary">Choose {MAX_MOVE} items or fewer.</span>}
    </div>}
    <ul className="divide-y divide-border rounded-control border border-border bg-surface">
      {shown.map(item => {
        const title = item.title || (item.kind === "managed_run" ? "Managed run" : "Unnamed session");
        const link = recordLink(item);
        const details = [
          item.kind === "managed_run" ? "Managed run" : "Session",
          item.provider ? providers[item.provider] ?? item.provider : null,
          item.role_id ? roleName(item.role_id) : null,
          item.workflow_id ? definitionName("workflow", item.workflow_id) : null,
          item.moved ? "Moved by you" : null,
        ].filter(Boolean).join(" · ");
        return <li key={item.key} className="flex min-w-0 items-start gap-3 px-3 py-3">
          {save && <label className="grid size-11 shrink-0 cursor-pointer place-items-center">
            <input type="checkbox" className="rr-focus size-4" checked={selected.has(item.key)}
              aria-label={`Select ${title}, ${timeLabel(item.updated_at)}`} onChange={() => toggle(item.key)} />
          </label>}
          <div className="min-w-0 flex-1 text-sm">
            <p className="break-words font-medium">{title}</p>
            <p className="break-words text-xs text-muted">{details}</p>
            <p className="text-xs text-secondary">
              <span title={timeLabel(item.updated_at)}>{agoWords(item.updated_at, now)}</span>
              {item.last_result && ` · ${resultWords(item.last_result)}`}
              {item.sent_back_at && ` · Sent back ${agoWords(item.sent_back_at, now)}`}
            </p>
            {link && <Link to={link} className={`${linkClass} text-xs`}>
              Open {item.kind === "managed_run" ? "run" : "session"}<span className="sr-only">: {title}</span>
            </Link>}
          </div>
        </li>;
      })}
    </ul>
    {shown.length < items.length && <button type="button" className={`${buttonClass} mt-3`} onClick={() => {
      setAll(true);
      setTimeout(() => list.current?.querySelectorAll("li")[FIRST]?.querySelector<HTMLElement>("input, a")?.focus());
    }}>
      Show all {items.length}
    </button>}
    {moving && save && <MoveDialog board={board} keys={keys} from={from} save={save} onClose={result => {
      setMoving(false);
      if (!result) return;
      setMoved(result);
      setSelected(new Set());
      // The button that opened the dialog is now disabled.
      setTimeout(() => list.current?.focus());
    }} />}
  </div>;
}
