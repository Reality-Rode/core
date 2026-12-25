import { useEffect, useState } from "react";
import { EmptyState, Page } from "@/components/shell";
import { loadKnowledge, loadProposals, type KnowledgeRow } from "@/lib/api";

export function KnowledgePage() {
  const [rows, setRows] = useState<KnowledgeRow[] | null>(null);
  const [proposals, setProposals] = useState<any[]>([]);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");

  const reload = () => {
    const t = Date.now();
    Promise.all([
      fetch(`/data/knowledge.json?t=${t}`).then(r => r.json()).catch(() => []),
      fetch(`/data/proposals.json?t=${t}`).then(r => r.json()).catch(() => []),
    ]).then(([k, p]) => { setRows(k); setProposals(p); });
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

  const suggestions = proposals.filter((p: any) => p.id && p.body);

  return (
    <Page title="Company notes" lede="notes the workers can read">
      {rows == null ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 ? (
        <EmptyState title="No documents" hint="Add Markdown under knowledge/ and re-export." />
      ) : (
        <ul className="space-y-3">
          {rows.map((row) => (
            <li key={row.id} className="rounded-control border border-border bg-surface p-4">
              <p className="font-medium">{row.id}</p>
              <div className="mt-1 h-1.5 bg-border rounded"><div className="h-1.5 bg-accent-mid rounded" style={{width: `${Math.min(100, (row.consult_count||0)*5)}%`}} /></div>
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
          ))}
        </ul>
      )}

      <div className="mt-8">
        <h2 className="text-sm font-medium mb-2">Suggested note</h2>
        <div className="space-y-2 mb-6">
          <input
            className="w-full rounded-control border border-border bg-page px-3 py-2 text-sm"
            placeholder="Title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
          <textarea
            className="w-full rounded-control border border-border bg-page px-3 py-2 text-sm h-24"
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
            {suggestions.map((p: any) => (
              <li key={p.id} className="rounded-control border border-border bg-surface p-4">
                {p.body && <p className="text-sm text-secondary whitespace-pre-wrap">{p.body}</p>}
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
