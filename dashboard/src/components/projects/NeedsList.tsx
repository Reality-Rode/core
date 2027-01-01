import { Link } from "react-router-dom";
import { EmptyState } from "@/components/shell";
import { StateMark } from "@/components/StateMark";
import { isAuthoringAvailable } from "@/lib/api";
import {
  actionLink, FEATURES_UNKNOWN, itemTitle, kindWords, moreWords, nothingWaiting, quietWords, reasonWords, tabLabel, uncheckedWords, waitWords, type NeedsItem, type NeedsYou,
} from "@/lib/needsYou";
import { readingWords } from "@/lib/projectBoard";
import { cn } from "@/lib/cn";
import { buttonClass, linkClass, projectsLink } from "./shared";

const CHATS_COVERED = "Only Claude Code, Codex, OpenCode and Grok Build chats that use RealityRode can be listed. Other chats may be waiting too.";

export function ProjectsTabs({ view, needs, scopeQuery }: { view: "projects" | "needs"; needs: NeedsYou; scopeQuery: string }) {
  const tab = (active: boolean) => cn("rr-focus inline-flex min-h-11 items-center border-b-2 px-3 text-sm font-semibold",
    active ? "border-accent-mid text-fg" : "border-transparent text-secondary hover:text-fg");
  return <nav aria-label="Projects views" className="mb-5 flex flex-wrap gap-1 border-b border-border">
    <Link to={projectsLink(scopeQuery)} aria-current={view === "projects" ? "page" : undefined}
      className={tab(view === "projects")}>Projects</Link>
    <Link to={projectsLink(scopeQuery, { view: "needs" })} aria-current={view === "needs" ? "page" : undefined}
      className={tab(view === "needs")}>{tabLabel(needs)}</Link>
  </nav>;
}

function NeedsRow({ item, maybe, showFeature, now, scopeQuery }: {
  item: NeedsItem; maybe?: boolean; showFeature: boolean; now: number; scopeQuery: string;
}) {
  const Title = maybe ? "h3" : "h2";
  const title = itemTitle(item);
  const link = actionLink(item);
  return <li className="flex min-w-0 flex-col items-start gap-2 rounded-control border border-border bg-surface p-4 text-sm">
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <StateMark state={maybe || item.kind === "proposal" ? "wait" : "attention"} label={maybe ? "May be waiting" : kindWords(item)} />
      <span className="text-secondary">{maybe && item.kind === "chat" ? quietWords(item, now) : waitWords(item, now)}</span>
    </div>
    <Title className="max-w-full break-words text-base font-semibold">{title}</Title>
    <dl className="grid max-w-full grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
      {item.reason && <><dt className="text-muted">Why</dt><dd className="break-words">{reasonWords(item)}</dd></>}
      {item.action && <><dt className="text-muted">What to do</dt><dd className="break-words">{item.action}</dd></>}
      {item.kind === "chat" && <><dt className="text-muted">{maybe ? "App" : "Answer in"}</dt><dd className="break-words">{item.app}</dd></>}
      {item.kind === "stop" && <><dt className="text-muted">Look for</dt><dd className="break-all font-mono text-xs leading-5">{item.session_id}</dd></>}
      {showFeature && item.kind !== "proposal" && <><dt className="text-muted">Feature</dt><dd className="break-words">{item.feature
        ? <Link className={linkClass} to={projectsLink(scopeQuery, { feature: item.feature.id })}>{item.feature.name}</Link>
        : "Not in a feature"}</dd></>}
    </dl>
    {link && <Link to={link.to} className={buttonClass}>{link.label}<span className="sr-only">: {title}</span></Link>}
  </li>;
}

export function NeedsList({ needs, now, scopeQuery }: { needs: NeedsYou; now: number; scopeQuery: string }) {
  const { items, maybe, checked, unavailable, featuresUnknown, error, missing, reading, reload } = needs;
  const retry = <button type="button" className={linkClass} onClick={() => void reload()}>Retry</button>;
  if (missing) {
    return <EmptyState title="This copy can't check what is waiting for you"
      hint="Open the up-to-date dashboard on your computer to see this list." />;
  }
  if (!checked) {
    return error ? <p role="alert" className="text-sm text-secondary">Could not check what is waiting for you. {error} {retry}</p>
      : <p role="status" className="text-sm text-muted">{reading ? readingWords(reading) : "Reading records… The first read can take a while."}</p>;
  }
  return <div className="flex flex-col gap-4">
    {reading && <p role="status" className="text-sm text-muted">{readingWords(reading)}</p>}
    {error && <p role="status" className="text-sm text-secondary">Could not refresh. {items.length
      ? "Showing the last records read." : "Something new may be waiting for you."} {error} {retry}</p>}
    {unavailable.length > 0 && <p role="status" className="text-sm text-secondary">{uncheckedWords(unavailable)} {retry}</p>}
    {featuresUnknown && items.length + maybe.items.length > 0 && <p role="status" className="text-sm text-secondary">{FEATURES_UNKNOWN}</p>}
    {items.some(item => item.kind !== "chat") && !isAuthoringAvailable() && <p className="text-sm text-secondary">
      This copy is read-only. To act on stops, runs and proposals, open the dashboard on your computer.</p>}
    {items.length > 0 && <ul className="flex flex-col gap-3">
      {items.map(item => <NeedsRow key={item.id} item={item} showFeature={!featuresUnknown} now={now} scopeQuery={scopeQuery} />)}
    </ul>}
    {nothingWaiting(needs) ? <EmptyState title="Nothing is known to be waiting for you." hint={CHATS_COVERED} />
      : <p className="text-xs text-muted">{CHATS_COVERED}</p>}
    {maybe.items.length > 0 && <section aria-labelledby="maybe-waiting" className="mt-4 flex flex-col gap-3">
      <div>
        <h2 id="maybe-waiting" className="text-base font-semibold">May be waiting</h2>
        <p className="mt-1 text-sm text-secondary">These chats went quiet. They may be finished or waiting for you, so they are not counted. {moreWords(maybe)}</p>
      </div>
      <ul className="flex flex-col gap-3">
        {maybe.items.map(item => <NeedsRow key={item.id} item={item} maybe showFeature={!featuresUnknown} now={now} scopeQuery={scopeQuery} />)}
      </ul>
    </section>}
  </div>;
}
