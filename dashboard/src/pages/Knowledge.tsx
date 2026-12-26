import { useEffect, useMemo, useState } from "react";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import {
  loadKnowledgeResult,
  loadProposalsResult,
  type KnowledgeRow,
  type ProposalRow,
} from "@/lib/api";

export function KnowledgePage() {
  const [rows, setRows] = useState<KnowledgeRow[] | null>(null);
  const [proposals, setProposals] = useState<ProposalRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");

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

  const submitCreate = async () => {
    if (!title.trim() || !body.trim()) return;
    await fetch("/api/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "create", title: title.trim(), body: body.trim() }),
    });
    setTitle("");
    setBody("");
    reload();
  };

  const acceptProposal = async (id: string) => {
    await fetch("/api/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "accept", id }),
    });
    reload();
  };

  const maxCount = useMemo(() => {
    if (!rows || rows.length === 0) return 0;
    return rows.reduce((max, r) => Math.max(max, r.consult_count ?? 0), 0);
  }, [rows]);

  const suggestions = proposals.filter((p) => p.id && p.body);

  return (
    <Page title="Company notes" lede="Notes and policies the workers can read, with real injection counts.">
      <ErrorBanner message={error} />

      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No documents" hint="Add Markdown under knowledge/ and re-export." />
      ) : (
        <ul className="space-y-3">
          {rows.map((row) => {
            const count = row.consult_count ?? 0;
            const widthPct = maxCount > 0 ? Math.round((count / maxCount) * 100) : 0;
            return (
              <li key={row.id} className="rounded-control border border-border bg-surface p-4">
                <p className="font-medium">{row.id}</p>
                <div className="mt-1 h-1.5 rounded bg-border">
                  <div
                    className="h-1.5 rounded bg-accent-mid"
                    style={{ width: `${widthPct}%` }}
                  />
                </div>
                <p className="mt-1 text-xs text-muted">
                  {row.type} · {row.owner} · confidence {row.confidence}
                  {row.effective_from ? ` · ${row.effective_from}` : ""}
                  {row.consult_count != null ? ` · consults ${row.consult_count}` : ""}
                </p>
                {row.tags?.length ? (
                  <p className="mt-1 text-xs text-secondary">{row.tags.join(", ")}</p>
                ) : null}
                {row.content ? (
                  <p className="mt-2 line-clamp-3 text-sm text-secondary">{row.content}</p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

      <div className="mt-8">
        <h2 className="mb-2 text-sm font-medium">Suggested note</h2>
        <div className="mb-6 space-y-2">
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
            onClick={submitCreate}
            className="rounded-control bg-accent px-4 py-1.5 text-sm text-accent-fg"
          >
            Suggested note
          </button>
        </div>

        {suggestions.length > 0 && (
          <ul className="space-y-3">
            {suggestions.map((p) => (
              <li key={p.id} className="rounded-control border border-border bg-surface p-4">
                {p.body && <p className="whitespace-pre-wrap text-sm text-secondary">{p.body}</p>}
                <button
                  onClick={() => acceptProposal(p.id)}
                  className="mt-2 rounded-control bg-accent px-3 py-1 text-sm text-accent-fg"
                >
                  Accept note
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Page>
  );
}
