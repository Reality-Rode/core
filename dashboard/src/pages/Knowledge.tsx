import { PolicyAssignments } from "@/components/PolicyAssignments";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams  } from "react-router-dom";
import { Copy, Search, SlidersHorizontal } from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { ChipList, Drawer, SubTabs } from "@/components/ui";
import { RecordType, typeClass } from "@/components/RecordType";
import { definitionName, displayName } from "@/lib/displayNames";
import { useTeamScope } from "@/lib/teamScope";
import {
  loadKnowledgeResult,
  loadProposalsResult,
  type KnowledgeRow,
  type ProposalRow,
} from "@/lib/api";

type KnowledgeTab = "docs" | "proposals";

const documentName = (row: KnowledgeRow) => row.type === "role" || row.type === "policy" || row.type === "workflow"
  ? definitionName(row.type, row.id) : displayName({ kind: row.type || "document", id: row.id });

export function KnowledgePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { catalog, refreshCatalog } = useTeamScope().snapshot;
  const organizationMap = catalog?.workflow.team_maps?.current;
  const policies = useMemo(() => new Map(organizationMap?.policies.map(policy => [policy.id, policy])), [organizationMap]);
  const [reportedRows, setReportedRows] = useState<KnowledgeRow[] | null>(null);
  const [proposals, setProposals] = useState<ProposalRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reportError, setReportError] = useState<string | null>(null);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [ownerFilter, setOwnerFilter] = useState("all");
  const [compact, setCompact] = useState(false);
  const [selectedDoc, setSelectedDoc] = useState<KnowledgeRow | null>(null);
  const [copiedId, setCopiedId] = useState(false);

  const rawTab = searchParams.get("tab");
  const activeTab: KnowledgeTab = rawTab === "proposals" ? "proposals" : "docs";
  const rows = useMemo(() => {
    if (!catalog?.knowledge) return reportedRows;
    if (!reportedRows) return catalog.knowledge;
    const counts = new Map(reportedRows.map(row => [row.id, row.consult_count]));
    return catalog.knowledge.map(row => ({ ...row, consult_count: counts.get(row.id) }));
  }, [catalog, reportedRows]);

  const setTab = (tabId: string) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", tabId);
    setSearchParams(next);
  };

  const reload = () => {
    void refreshCatalog();
    setRevision(current => current + 1);
  };

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    if (activeTab === "docs") {
      setReportError(null);
      void loadKnowledgeResult(Date.now(), signal).then(result => {
        if (signal.aborted) return;
        if (result.error) setReportError("Document supply counts could not be loaded.");
        else setReportedRows(result.data);
      });
    } else {
      setProposalError(null);
      void loadProposalsResult(Date.now(), signal).then(result => {
        if (signal.aborted) return;
        if (result.error) setProposalError("Note proposals could not be loaded.");
        else setProposals(result.data);
      });
    }
    return () => controller.abort();
  }, [activeTab, revision]);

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
      setError("Unable to save this suggestion. Check the local authoring service and try again.");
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
        const policy = policies.get(row.id);
        const hay = `${policy?.name ?? documentName(row)} ${policy?.description ?? ""} ${row.id} ${row.type} ${row.owner} ${(row.tags ?? []).join(" ")} ${row.content ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rows, query, typeFilter, ownerFilter, policies]);

  const maxCount = useMemo(() => {
    if (!rows || rows.length === 0) return 0;
    return rows.reduce((max, r) => Math.max(max, r.consult_count ?? 0), 0);
  }, [rows]);

  const suggestions = proposals?.filter((p) => p.id && p.body);
  const suppliedAtLeastOnce = rows?.filter((row) => typeof row.consult_count === "number" && row.consult_count > 0).length ?? 0;
  const occurrenceCount = rows?.reduce((total, row) => total + (row.consult_count ?? 0), 0) ?? 0;

  const docKind = (type: string) => {
    const normalized = type.toLowerCase();
    return ["policy", "note", "fact", "workflow", "role", "system"].includes(normalized) ? normalized : "other";
  };
  const copySelectedId = async () => {
    if (!selectedDoc) return;
    try { await navigator.clipboard.writeText(selectedDoc.id); setCopiedId(true); window.setTimeout(() => setCopiedId(false), 1600); }
    catch { setCopiedId(false); }
  };

  return (
    <Page title="Instructions and policies" lede="Browse the guidance available to the system and see where it was supplied.">
      <ErrorBanner message={error} />
      <ErrorBanner message={activeTab === "docs" ? reportError : proposalError} />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <SubTabs
          ariaLabel="Knowledge sections"
          active={activeTab}
          onChange={setTab}
          tabs={[
            { id: "docs", label: "Documents", count: rows?.length },
            { id: "proposals", label: "Proposals", count: suggestions?.length },
          ]}
        />
        <Link
          to="/studio?tab=policies"
          className="rounded-control border border-border bg-surface px-3 py-1.5 text-xs font-medium text-accent-mid hover:bg-accent-tint"
        >
          Author in Studio →
        </Link>
      </div>

      {activeTab === "docs" ? (
        <div className="space-y-4">
          <div className="sticky top-14 z-10 flex flex-wrap items-center gap-2 rounded-control border border-border bg-surface/95 p-3 backdrop-blur-sm">
            <div className="relative min-w-48 flex-1">
              <Search size={14} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-muted" />
              <input
                aria-label="Search instructions by title, ID, tags or content"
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

          {rows == null && !reportError ? (
            <p className="text-sm text-muted">Loading…</p>
          ) : rows == null ? null : rows.length === 0 ? (
            <EmptyState title="No documents" hint="Add Markdown under knowledge/ and re-export." />
          ) : filteredDocs.length === 0 ? (
            <EmptyState title="No matching documents" hint="Adjust search, type, or owner filters." />
          ) : (
            <>
            {reportedRows && <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface px-4 py-3 text-sm">
              <p><span className="font-semibold">{suppliedAtLeastOnce} of {rows.length}</span> documents were supplied at least once.</p>
              <p className="text-secondary">{occurrenceCount} total supply occurrences · practice and live work combined</p>
            </div>}
            <ul className={compact ? "space-y-1.5" : "space-y-3"}>
              {filteredDocs.map((row) => {
                const count = row.consult_count;
                const widthPct = count != null && maxCount > 0 ? Math.round((count / maxCount) * 100) : 0;
                const policy = policies.get(row.id);
                const title = policy?.name || documentName(row);
                return (
                  <li
                    key={row.id}
                    className={`rounded-control border border-border border-l-4 border-l-[var(--rr-edge)] bg-surface transition hover:border-border-strong ${typeClass(docKind(row.type))} ${
                      compact ? "px-3 py-2" : "p-4"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => setSelectedDoc(row)}
                        className="rr-focus inline-flex min-h-10 min-w-0 items-center gap-2 rounded-control text-left font-medium text-fg hover:text-accent-mid"
                        aria-label={`Open ${title}`}
                      >
                        <RecordType kind={docKind(row.type)} compact />
                        <span className="min-w-0 break-words">{title}</span>
                      </button>
                      <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted"><span>{row.owner || "Owner unavailable"}</span><span aria-hidden="true">·</span><span>{count == null ? "Supply count unavailable" : `${count} supply occurrences`}</span></span>
                    </div>
                    {count != null && <div className="mt-2 h-1.5 rounded bg-border" aria-label={`${count} supply occurrences`}>
                      <div
                        className="h-1.5 rounded bg-accent-mid"
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>}
                    {policy && <PolicyAssignments map={organizationMap} id={row.id} />}
                    {!compact ? (
                      <>
                        {row.tags?.length ? (
                          <div className="mt-2">
                            <ChipList items={row.tags} limit={5} />
                          </div>
                        ) : null}
                        {policy?.description || row.content ? (
                          <p className="mt-2 line-clamp-3 text-sm text-secondary">{policy?.description || row.content}</p>
                        ) : null}
                      </>
                    ) : null}
                  </li>
                );
              })}
            </ul>
            </>
          )}
        </div>
      ) : (
        <div className="space-y-6">
          <div className="rounded-control border border-border bg-surface p-4">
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
          </div>

          {!suggestions && !proposalError ? <p role="status" className="text-sm text-muted">Loading proposals…</p>
          : !suggestions ? null : suggestions.length === 0 ? (
            <EmptyState title="No pending proposals" hint="Submit a note above or generate proposals from pipeline runs." />
          ) : (
            <ul className="space-y-3">
              {suggestions.map((p) => (
                <li key={p.id} className="rounded-control border border-border bg-surface p-4">
                  <p className="font-mono text-xs text-muted">{p.id} · {p.path}</p>
                  {p.body && <p className="mt-2 whitespace-pre-wrap text-sm text-secondary">{p.body}</p>}
                  <button
                    type="button"
                    onClick={() => acceptProposal(p.id)}
                    className="mt-3 rounded-control bg-accent px-3 py-1 text-sm text-accent-fg"
                  >
                    Accept note
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <Drawer
        open={Boolean(selectedDoc)}
        onClose={() => setSelectedDoc(null)}
        title={selectedDoc ? policies.get(selectedDoc.id)?.name || documentName(selectedDoc) : "Document"}
        headerActions={selectedDoc ? <button type="button" onClick={copySelectedId} className="rr-focus inline-flex min-h-11 items-center gap-1.5 rounded-control border border-border px-3 text-xs" aria-label="Copy document ID"><Copy size={14} />{copiedId ? "Copied" : "Copy ID"}</button> : null}
        subtitle={
          selectedDoc
            ? `${selectedDoc.owner || "Owner unavailable"} · ${selectedDoc.source || "Source unavailable"}`
            : undefined
        }
      >
        {selectedDoc ? (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted"><span>Purpose: {selectedDoc.tags?.[0] || "Purpose unavailable"}</span><span>{selectedDoc.effective_from ? `Effective from ${selectedDoc.effective_from}` : "Effective date unavailable"}</span><span>{selectedDoc.consult_count == null ? "Supply count unavailable" : `${selectedDoc.consult_count} supply occurrences`}</span></div>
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
            <details className="rounded-xl border border-border p-3"><summary className="rr-focus cursor-pointer text-xs font-semibold">Technical details</summary><dl className="mt-2 grid gap-1 text-xs"><dt className="text-muted">Document ID</dt><dd className="num break-all">{selectedDoc.id}</dd><dt className="mt-1 text-muted">Document type</dt><dd>{selectedDoc.type}</dd><dt className="mt-1 text-muted">Confidence</dt><dd>{selectedDoc.confidence}</dd></dl></details>
          </div>
        ) : null}
      </Drawer>
    </Page>
  );
}
