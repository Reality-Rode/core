import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams  } from "react-router-dom";
import { FileText, Search, SlidersHorizontal } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { ChipList, Drawer, SubTabs } from "@/components/ui";
import {
  loadKnowledgeResult,
  loadProposalsResult,
  type KnowledgeRow,
  type ProposalRow,
} from "@/lib/api";

type KnowledgeTab = "docs" | "proposals";

export function KnowledgePage() {
  const notesEnabled = Boolean(document.querySelector('meta[name="rr-notes-token"]'));
  const [searchParams, setSearchParams] = useSearchParams();
  const [rows, setRows] = useState<KnowledgeRow[] | null>(null);
  const [proposals, setProposals] = useState<ProposalRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [ownerFilter, setOwnerFilter] = useState("all");
  const [compact, setCompact] = useState(false);
  const [selectedDoc, setSelectedDoc] = useState<KnowledgeRow | null>(null);

  const rawTab = searchParams.get("tab");
  const activeTab: KnowledgeTab = rawTab === "proposals" ? "proposals" : "docs";

  const setTab = (tabId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", tabId);
    setSearchParams(next);
  };

  const reload = () => {
    const t = Date.now();
    Promise.all([loadKnowledgeResult(t), loadProposalsResult(t)]).then(([kRes, pRes]) => {
      setRows(kRes.data);
      setProposals(pRes.data);
      const errs = [kRes.error, pRes.error].filter(Boolean);
      setError(errs.length > 0 ? errs.join("; ") : null);
    });
  };

  useEffect(() => {
    reload();
  }, []);

  const getNotesHeaders = (): Record<string, string> => {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    const token = document.querySelector<HTMLMetaElement>('meta[name="rr-notes-token"]')?.content?.trim();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
    return headers;
  };

  const saveNote = async (payload: object): Promise<boolean> => {
    try {
      const response = await fetch(`/api/orgs/${window.location.pathname.split("/")[2]}/notes`, {
        method: "POST",
        headers: getNotesHeaders(),
        body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok || result.ok === false) throw new Error(result.error || `HTTP ${response.status}`);
      return true;
    } catch (err) {
      setError(`Unable to save note: ${err instanceof Error ? err.message : String(err)}`);
      return false;
    }
  };

  const submitCreate = async () => {
    if (!title.trim() || !body.trim()) return;
    if (!await saveNote({ action: "create", title: title.trim(), body: body.trim() })) return;
    setTitle("");
    setBody("");
    reload();
  };

  const acceptProposal = async (id: string) => {
    if (await saveNote({ action: "accept", id })) reload();
  };

  const types = useMemo(() => {
    if (!rows) return [];
    return Array.from(new Set(rows.map((r) => r.type).filter(Boolean))).sort();
  }, [rows]);

  const owners = useMemo(() => {
    if (!rows) return [];
    return Array.from(new Set(rows.map((r) => r.owner).filter(Boolean))).sort();
  }, [rows]);

  const filteredDocs = useMemo(() => {
    if (!rows) return [];
    const q = query.trim().toLowerCase();
    return rows.filter((row) => {
      if (typeFilter !== "all" && row.type !== typeFilter) return false;
      if (ownerFilter !== "all" && row.owner !== ownerFilter) return false;
      if (q) {
        const hay = `${row.id} ${row.type} ${row.owner} ${(row.tags ?? []).join(" ")} ${row.content ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rows, query, typeFilter, ownerFilter]);

  const maxCount = useMemo(() => {
    if (!rows || rows.length === 0) return 0;
    return rows.reduce((max, r) => Math.max(max, r.consult_count ?? 0), 0);
  }, [rows]);

  const suggestions = proposals.filter((p) => p.id && p.body);

  return (
    <Page title="Company notes" lede="Notes and policies the workers can read, with real injection counts.">
      <ErrorBanner message={error} />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <SubTabs
          ariaLabel="Knowledge sections"
          active={activeTab}
          onChange={setTab}
          tabs={[
            { id: "docs", label: "Documents", count: rows?.length },
            { id: "proposals", label: "Proposals", count: suggestions.length },
          ]}
        />
        {notesEnabled && <Link
          to="/studio?tab=policies"
          className="rounded-control border border-border bg-surface px-3 py-1.5 text-xs font-medium text-accent-mid hover:bg-accent-tint"
        >
          Author in Studio →
        </Link>}
      </div>

      {activeTab === "docs" ? (
        <div className="space-y-4">
          <div className="sticky top-14 z-10 flex flex-wrap items-center gap-2 rounded-control border border-border bg-surface/95 p-3 backdrop-blur-sm">
            <div className="relative min-w-48 flex-1">
              <Search size={14} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-muted" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search doc ID, tags, or content…"
                className="w-full rounded-control border border-border bg-page py-1.5 pr-3 pl-8 text-sm"
              />
            </div>
            <select
              aria-label="Filter by type"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs"
            >
              <option value="all">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <select
              aria-label="Filter by owner"
              value={ownerFilter}
              onChange={(e) => setOwnerFilter(e.target.value)}
              className="rounded-control border border-border bg-page px-2.5 py-1.5 text-xs"
            >
              <option value="all">All owners</option>
              {owners.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
            <button
              type="button"
              aria-pressed={compact}
              onClick={() => setCompact((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-control border px-2.5 py-1.5 text-xs font-medium ${
                compact
                  ? "border-accent bg-accent-tint text-accent-mid"
                  : "border-border bg-surface text-secondary hover:bg-page"
              }`}
            >
              <SlidersHorizontal size={13} />
              <span>{compact ? "Compact" : "Comfortable"}</span>
            </button>
            <span className="num ml-auto text-xs text-muted">
              {filteredDocs.length} doc{filteredDocs.length === 1 ? "" : "s"}
            </span>
          </div>

          {rows == null ? (
            <p className="text-sm text-muted">Loading…</p>
          ) : rows.length === 0 ? (
            <EmptyState title="No documents" hint="Add Markdown under knowledge/ and re-export." />
          ) : filteredDocs.length === 0 ? (
            <EmptyState title="No matching documents" hint="Adjust search, type, or owner filters." />
          ) : (
            <ul className={compact ? "space-y-1.5" : "space-y-3"}>
              {filteredDocs.map((row) => {
                const count = row.consult_count ?? 0;
                const widthPct = maxCount > 0 ? Math.round((count / maxCount) * 100) : 0;
                return (
                  <li
                    key={row.id}
                    onClick={() => setSelectedDoc(row)}
                    className={`cursor-pointer rounded-control border border-border bg-surface transition hover:border-border-strong ${
                      compact ? "px-3 py-2" : "p-4"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedDoc(row);
                        }}
                        className="inline-flex items-center gap-1.5 text-left font-medium text-fg hover:text-accent-mid"
                      >
                        <FileText size={14} className="shrink-0 text-muted" />
                        <span>{row.id}</span>
                      </button>
                      <span className="num text-xs text-muted">
                        {row.type} · {row.owner} · conf {row.confidence}
                        {row.consult_count != null ? ` · consults ${row.consult_count}` : ""}
                      </span>
                    </div>
                    <div className="mt-1.5 h-1.5 rounded bg-border">
                      <div
                        className="h-1.5 rounded bg-accent-mid"
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>
                    {!compact ? (
                      <>
                        {row.tags?.length ? (
                          <div className="mt-2">
                            <ChipList items={row.tags} limit={5} />
                          </div>
                        ) : null}
                        {row.content ? (
                          <p className="mt-2 line-clamp-3 text-sm text-secondary">{row.content}</p>
                        ) : null}
                      </>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      ) : (
        <div className="space-y-6">
          {notesEnabled && <div className="rounded-control border border-border bg-surface p-4">
            <h2 className="mb-2 text-sm font-medium">Suggest a new note</h2>
            <div className="space-y-2">
              <input
                className="w-full rounded-control border border-border bg-page px-3 py-2 text-sm"
                placeholder="Title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
              <textarea
                className="h-24 w-full rounded-control border border-border bg-page px-3 py-2 text-sm"
                placeholder="Note text"
                value={body}
                onChange={(e) => setBody(e.target.value)}
              />
              <button
                type="button"
                onClick={submitCreate}
                className="rounded-control bg-accent px-4 py-1.5 text-sm text-accent-fg"
              >
                Suggested note
              </button>
            </div>
          </div>}

          {suggestions.length === 0 ? (
            <EmptyState title="No pending proposals" hint={notesEnabled ? "Submit a note above or generate proposals from pipeline runs." : "New proposals will appear here."} />
          ) : (
            <ul className="space-y-3">
              {suggestions.map((p) => (
                <li key={p.id} className="rounded-control border border-border bg-surface p-4">
                  <p className="font-mono text-xs text-muted">{p.id} · {p.path}</p>
                  {p.body && <p className="mt-2 whitespace-pre-wrap text-sm text-secondary">{p.body}</p>}
                  {notesEnabled && <button
                    type="button"
                    onClick={() => acceptProposal(p.id)}
                    className="mt-3 rounded-control bg-accent px-3 py-1 text-sm text-accent-fg"
                  >
                    Accept note
                  </button>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <Drawer
        open={Boolean(selectedDoc)}
        onClose={() => setSelectedDoc(null)}
        title={selectedDoc?.id ?? "Document"}
        subtitle={
          selectedDoc
            ? `${selectedDoc.type} · owner ${selectedDoc.owner} · confidence ${selectedDoc.confidence}${selectedDoc.consult_count != null ? ` · consults ${selectedDoc.consult_count}` : ""}`
            : undefined
        }
      >
        {selectedDoc ? (
          <div className="space-y-4">
            {selectedDoc.effective_from ? (
              <p className="text-xs text-muted">Effective from: {selectedDoc.effective_from}</p>
            ) : null}
            {selectedDoc.tags?.length ? (
              <div>
                <p className="mb-1 text-xs font-medium text-muted">Tags</p>
                <ChipList items={selectedDoc.tags} limit={10} />
              </div>
            ) : null}
            <div className="rounded-control border border-border bg-page p-4">
              <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-fg">
                {selectedDoc.content || "No content available."}
              </pre>
            </div>
          </div>
        ) : null}
      </Drawer>
    </Page>
  );
}
