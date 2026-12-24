import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import { ChevronRight, Clock } from "lucide-react";
import { AppShell } from "@/components/shell";
import { Avatar, EmptyLine, Prose, Segmented, fieldClass } from "@/components/ui";
import {
  ancestorIds,
  docById,
  documents,
  docsUnder,
  knowledgeTree,
  proposals,
  reviewAgeDays,
  type Doc,
  type KNode,
} from "@/lib/data";
import { cn } from "@/lib/cn";
import { useUi } from "@/lib/store";

type Search = { doc?: string };

export const Route = createFileRoute("/knowledge")({
  validateSearch: (search: Record<string, unknown>): Search => {
    const out: Search = {};
    if (typeof search.doc === "string" && search.doc) out.doc = search.doc;
    return out;
  },
  head: () => ({ meta: [{ title: "Knowledge · Keel" }] }),
  component: KnowledgePage,
});

function KnowledgePage() {
  return (
    <AppShell>
      <Knowledge />
    </AppShell>
  );
}

type Pane = "tree" | "list" | "doc";
type Draft = { owner: string; confidence: number; lastReviewed: string };

function parentFolder(docId: string) {
  const trail = ancestorIds(docId);
  return trail[trail.length - 2] ?? "rules";
}

function Knowledge() {
  const search = Route.useSearch();
  const navigate = useNavigate();
  const decisions = useUi((s) => s.decisions);
  const decide = useUi((s) => s.decideProposal);
  const docId = docById(search.doc ?? "") ? search.doc! : "rule.refund.window";
  const doc = docById(docId)!;
  const [folder, setFolder] = useState(() => parentFolder(docId));
  const [pane, setPane] = useState<Pane>("doc");
  const [treeOpen, setTreeOpen] = useState(true);
  const [width, setWidth] = useState(280);
  const [raw, setRaw] = useState(false);
  const [expanded, setExpanded] = useState<string[]>(() => ancestorIds(docId));
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});

  useEffect(() => {
    setExpanded((curr) => Array.from(new Set([...curr, ...ancestorIds(docId)])));
    setFolder(parentFolder(docId));
    setRaw(false);
  }, [docId]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key === "\\") {
        event.preventDefault();
        setTreeOpen((open) => !open);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const draft = drafts[doc.id] ?? {
    owner: doc.owner,
    confidence: doc.confidence,
    lastReviewed: doc.lastReviewed,
  };

  function patch(partial: Partial<Draft>) {
    setDrafts((curr) => ({
      ...curr,
      [doc.id]: { ...draft, ...partial },
    }));
  }

  const listed = docsUnder(folder);
  const proposal = doc.proposalId ? proposals.find((item) => item.id === doc.proposalId) : undefined;
  const decision = proposal ? decisions[proposal.id] : undefined;

  function openDoc(id: string) {
    navigate({ to: "/knowledge", search: { doc: id } });
    setPane("doc");
  }

  function openFolder(id: string) {
    setFolder(id);
    const inside = docsUnder(id);
    if (!inside.some((item) => item.id === docId) && inside[0]) openDoc(inside[0].id);
    else setPane("list");
  }

  const heatmap = useMemo(
    () =>
      documents.map((item) => {
        const reviewed = item.id === doc.id ? draft.lastReviewed : item.lastReviewed;
        return { item, days: reviewAgeDays(reviewed) };
      }),
    [doc.id, draft.lastReviewed],
  );

  return (
    <div className="flex flex-col md:h-full md:overflow-hidden">
      <header className="border-b border-border px-4 py-3 md:px-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-xl font-medium tracking-tight">Knowledge</h1>
            <p className="mt-1 text-sm text-secondary">
              Rules the agents are supposed to consult. Stale clusters show up before you open them.
            </p>
          </div>
          <div className="md:hidden">
            <Segmented
              label="Knowledge panes"
              value={pane}
              onChange={setPane}
              options={[
                { value: "tree", label: "Tree" },
                { value: "list", label: "List" },
                { value: "doc", label: "Doc" },
              ]}
            />
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <p className="text-kicker tracking-wide text-muted uppercase">Freshness</p>
          <div className="flex flex-wrap gap-1" aria-label="Freshness heatmap">
            {heatmap.map(({ item, days }) => (
              <button
                key={item.id}
                type="button"
                title={`${item.title} · reviewed ${days}d ago`}
                onClick={() => openDoc(item.id)}
                className={cn(
                  "size-4 border",
                  item.id === doc.id && "outline outline-2 outline-offset-1 outline-accent",
                  days < 30 && "border-pass bg-pass-tint",
                  days >= 30 && days < 90 && "border-border bg-page",
                  days >= 90 && "border-warn bg-warn-tint",
                )}
              />
            ))}
          </div>
          <p className="text-kicker text-muted">Fresh under 30d · due by 90 · stale after</p>
        </div>
      </header>
      <div className="flex min-h-0 flex-1 flex-col md:flex-row md:overflow-hidden">
        {treeOpen ? (
          <aside
            className={cn(
              "k-tree overflow-y-auto md:shrink-0 md:border-r md:border-border",
              pane !== "tree" && "hidden md:block",
            )}
            style={{ ["--tree-w" as string]: `${width}px` }}
          >
            <Tree
              nodes={knowledgeTree}
              expanded={expanded}
              folder={folder}
              docId={docId}
              onToggle={(id) =>
                setExpanded((curr) => (curr.includes(id) ? curr.filter((item) => item !== id) : [...curr, id]))
              }
              onFolder={openFolder}
              onDoc={openDoc}
            />
          </aside>
        ) : (
          <button
            type="button"
            className="hidden h-full w-8 border-r border-border text-kicker tracking-wide text-muted md:block"
            onClick={() => setTreeOpen(true)}
          >
            <span className="k-rail">Tree</span>
          </button>
        )}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize knowledge tree"
          className={cn("hidden w-1 cursor-col-resize bg-border hover:bg-accent md:block", !treeOpen && "md:hidden")}
          onPointerDown={(event) => {
            const startX = event.clientX;
            const startW = width;
            function move(ev: PointerEvent) {
              setWidth(Math.min(480, Math.max(200, startW + ev.clientX - startX)));
            }
            function up() {
              window.removeEventListener("pointermove", move);
              window.removeEventListener("pointerup", up);
            }
            window.addEventListener("pointermove", move);
            window.addEventListener("pointerup", up);
          }}
        />
        <section className={cn("md:w-80 md:shrink-0 md:overflow-y-auto md:border-r md:border-border", pane !== "list" && "hidden md:block")}>
          <p className="px-4 pt-3 text-kicker tracking-wide text-muted uppercase">{listed.length} in this branch</p>
          {listed.length === 0 ? (
            <EmptyLine>This branch has no documents.</EmptyLine>
          ) : (
            <ul>
              {listed.map((item) => (
                <li key={item.id} className="border-b border-border">
                  <button
                    type="button"
                    onClick={() => openDoc(item.id)}
                    className={cn(
                      "flex w-full items-start gap-2 px-4 py-2 text-left",
                      item.id === doc.id ? "bg-accent-tint" : "hover:bg-page",
                    )}
                  >
                    <span className="min-w-0 flex-1 py-2">
                      <span className="block truncate text-sm font-medium">{item.title}</span>
                      <span className="mt-1 flex flex-wrap items-center gap-2">
                        <span className="border border-border px-1 text-kicker tracking-wide text-secondary uppercase">
                          {item.type}
                        </span>
                        <Stale days={reviewAgeDays(item.id === doc.id ? draft.lastReviewed : item.lastReviewed)} />
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className={cn("min-w-0 flex-1 md:overflow-y-auto", pane !== "doc" && "hidden md:block")}>
          <DocView
            doc={doc}
            draft={draft}
            raw={raw}
            setRaw={setRaw}
            patch={patch}
            proposal={proposal}
            decision={decision}
            onDecide={(id, value) => decide(id, value)}
          />
        </section>
      </div>
      <p className="sr-only">Press Control or Command backslash to collapse the tree.</p>
    </div>
  );
}

function Tree({
  nodes,
  expanded,
  folder,
  docId,
  onToggle,
  onFolder,
  onDoc,
  depth = 0,
}: {
  nodes: KNode[];
  expanded: string[];
  folder: string;
  docId: string;
  onToggle: (id: string) => void;
  onFolder: (id: string) => void;
  onDoc: (id: string) => void;
  depth?: number;
}) {
  return (
    <ul>
      {nodes.map((node) => {
        const open = expanded.includes(node.id);
        const isDoc = Boolean(node.docId);
        return (
          <li key={node.id}>
            <div className="flex items-center" style={{ paddingLeft: depth * 12 }}>
              {node.children ? (
                <button
                  type="button"
                  aria-label={open ? `Collapse ${node.label}` : `Expand ${node.label}`}
                  className="inline-flex size-7 items-center justify-center"
                  onClick={() => onToggle(node.id)}
                >
                  <ChevronRight className={cn("size-3.5 transition-transform duration-150", open && "rotate-90")} />
                </button>
              ) : (
                <span className="inline-block w-7" />
              )}
              <button
                type="button"
                onClick={() => (isDoc && node.docId ? onDoc(node.docId) : onFolder(node.id))}
                className={cn(
                  "h-8 min-w-0 flex-1 truncate pr-3 text-left text-sm",
                  (isDoc && node.docId === docId) || (!isDoc && node.id === folder)
                    ? "font-medium text-accent"
                    : "text-fg",
                )}
              >
                {node.label}
              </button>
            </div>
            {node.children && open ? (
              <Tree
                nodes={node.children}
                expanded={expanded}
                folder={folder}
                docId={docId}
                onToggle={onToggle}
                onFolder={onFolder}
                onDoc={onDoc}
                depth={depth + 1}
              />
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function Stale({ days }: { days: number }) {
  const stale = days >= 90;
  return (
    <span className={cn("inline-flex items-center gap-1 text-kicker", stale ? "text-warn" : "text-muted")}>
      <Clock className="size-3" aria-hidden />
      {days}d
    </span>
  );
}

function DocView({
  doc,
  draft,
  raw,
  setRaw,
  patch,
  proposal,
  decision,
  onDecide,
}: {
  doc: Doc;
  draft: Draft;
  raw: boolean;
  setRaw: (value: boolean) => void;
  patch: (partial: Partial<Draft>) => void;
  proposal?: { id: string; title: string; sourceFailure: string };
  decision?: "accepted" | "dismissed";
  onDecide: (id: string, value: "accepted" | "dismissed") => void;
}) {
  const days = reviewAgeDays(draft.lastReviewed);
  return (
    <article className="px-4 py-4 md:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-kicker tracking-wide text-muted uppercase">{doc.type}</p>
          <h2 className="mt-1 text-lg font-medium">{doc.title}</h2>
          <p className="num mt-1 text-kicker text-muted">{doc.id}</p>
        </div>
        <div className="inline-flex h-9 overflow-hidden rounded-control border border-border">
          <button
            type="button"
            aria-pressed={!raw}
            className={cn("px-3 text-sm font-medium", !raw ? "bg-accent-tint text-accent" : "text-secondary")}
            onClick={() => setRaw(false)}
          >
            Rendered
          </button>
          <button
            type="button"
            aria-pressed={raw}
            className={cn("px-3 text-sm font-medium", raw ? "bg-accent-tint text-accent" : "text-secondary")}
            onClick={() => setRaw(true)}
          >
            Raw
          </button>
        </div>
      </div>
      {proposal && decision !== "dismissed" ? (
        <div className={cn("mt-4 border px-3 py-3", decision === "accepted" ? "border-pass bg-pass-tint" : "border-warn bg-warn-tint")}>
          <p className="text-sm font-medium">{decision === "accepted" ? "Accepted" : "Proposal from a production failure"}</p>
          <p className="mt-1 text-sm text-secondary">{proposal.title}</p>
          <p className="num mt-1 text-kicker text-muted">{proposal.sourceFailure}</p>
          {decision !== "accepted" ? (
            <div className="mt-3 flex gap-2">
              <button
                type="button"
                className="h-9 rounded-control bg-accent px-3 text-sm font-medium text-accent-fg"
                onClick={() => onDecide(proposal.id, "accepted")}
              >
                Accept
              </button>
              <button
                type="button"
                className="h-9 rounded-control border border-border-strong px-3 text-sm font-medium"
                onClick={() => onDecide(proposal.id, "dismissed")}
              >
                Dismiss
              </button>
            </div>
          ) : (
            <p className="mt-2 text-sm text-pass">Queued for the next knowledge stack.</p>
          )}
        </div>
      ) : null}
      <div className="mt-5 grid gap-6 lg:grid-cols-12">
        <dl className="space-y-3 text-sm lg:col-span-4">
          <div>
            <dt className="text-kicker tracking-wide text-muted uppercase">Owner</dt>
            <dd className="mt-1 flex items-center gap-2">
              <Avatar name={draft.owner || "?"} />
              <input
                className={fieldClass}
                value={draft.owner}
                aria-label="Owner"
                onChange={(event) => patch({ owner: event.target.value })}
              />
            </dd>
          </div>
          <div>
            <dt className="text-kicker tracking-wide text-muted uppercase">Confidence</dt>
            <dd className="mt-1">
              <input
                className={fieldClass}
                type="number"
                min={0}
                max={100}
                aria-label="Confidence percent"
                value={Math.round(draft.confidence * 100)}
                onChange={(event) => {
                  const next = Number(event.target.value);
                  if (Number.isNaN(next)) return;
                  patch({ confidence: Math.min(100, Math.max(0, next)) / 100 });
                }}
              />
              <div className="mt-2 h-1 bg-page">
                <div className="h-full bg-accent" style={{ width: `${Math.round(draft.confidence * 100)}%` }} />
              </div>
            </dd>
          </div>
          <div>
            <dt className="text-kicker tracking-wide text-muted uppercase">Last reviewed</dt>
            <dd className="mt-1">
              <input
                className={fieldClass}
                type="date"
                aria-label="Last reviewed"
                value={draft.lastReviewed}
                onChange={(event) => patch({ lastReviewed: event.target.value })}
              />
              <p className="mt-1">
                <Stale days={days} />
              </p>
            </dd>
          </div>
          <div>
            <dt className="text-kicker tracking-wide text-muted uppercase">Effective</dt>
            <dd className="mt-1 text-secondary">{doc.effective}</dd>
          </div>
          <div>
            <dt className="text-kicker tracking-wide text-muted uppercase">Tags</dt>
            <dd className="mt-1 text-secondary">{doc.tags.join(", ")}</dd>
          </div>
        </dl>
        <div className="lg:col-span-8">
          {raw ? (
            <pre className="num overflow-x-auto border border-border bg-page p-3 text-xs leading-5 whitespace-pre-wrap">
              {`---\nid: ${doc.id}\ntype: ${doc.type}\nowner: ${draft.owner}\nconfidence: ${draft.confidence}\nlast_reviewed: ${draft.lastReviewed}\neffective: ${doc.effective}\n---\n\n${doc.body}`}
            </pre>
          ) : (
            <Prose text={doc.body} />
          )}
          <div className="mt-6 border-t border-border pt-4">
            <h3 className="text-kicker tracking-wide text-muted uppercase">Provenance</h3>
            {doc.provenance.length === 0 ? (
              <p className="mt-2 text-sm text-secondary">No production failure has cited this yet.</p>
            ) : (
              <ul className="mt-2 space-y-1">
                {doc.provenance.map((item) => (
                  <li key={item.label}>
                    {item.traceId ? (
                      <Link to="/traces" search={{ id: item.traceId }} className="text-sm text-accent">
                        {item.label}
                      </Link>
                    ) : (
                      <span className="text-sm">{item.label}</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </article>
  );
}
