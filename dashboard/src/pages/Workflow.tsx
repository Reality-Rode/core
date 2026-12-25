import { useEffect, useState } from "react";
import { EmptyState, Page } from "@/components/shell";

interface WorkflowData {
  role_id: string;
  step: string;
  model_hint?: string;
  injected_ids?: string[];
  omitted_ids?: string[];
  alignment?: {
    in_scope?: boolean;
    reasons?: string[];
  };
}

export function WorkflowPage() {
  const [data, setData] = useState<WorkflowData | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    const ts = Date.now();
    fetch(`/data/workflow.json?t=${ts}`)
      .then((res) => {
        if (!res.ok) throw new Error("missing");
        return res.json();
      })
      .then((json) => {
        setData(json);
        setLoaded(true);
      })
      .catch(() => {
        setData(null);
        setLoaded(true);
      });
  }, []);

  return (
    <Page
      title="Workflow"
      lede="The role this run is supposed to be, and the notes it was given."
    >
      {!loaded ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : !data ? (
        <EmptyState
          title="No workflow yet. Export from the pipeline."
          hint=""
        />
      ) : (
        <div className="space-y-4 text-sm">
          <div>
            <span className="text-muted">Role</span>
            <div className="font-medium">{data.role_id}</div>
          </div>
          <div>
            <span className="text-muted">Step</span>
            <div className="font-medium">{data.step}</div>
          </div>
          {data.model_hint ? (
            <div>
              <span className="text-muted">Model hint</span>
              <div className="font-medium">{data.model_hint}</div>
            </div>
          ) : null}
          <div>
            <span className="text-muted">Injected notes</span>
            {data.injected_ids && data.injected_ids.length > 0 ? (
              <ul className="mt-1 list-disc pl-5">
                {data.injected_ids.map((id, i) => (
                  <li key={i}>{id}</li>
                ))}
              </ul>
            ) : (
              <div className="text-muted">None</div>
            )}
          </div>
          <div>
            <span className="text-muted">Left out</span>
            {data.omitted_ids && data.omitted_ids.length > 0 ? (
              <ul className="mt-1 list-disc pl-5">
                {data.omitted_ids.map((id, i) => (
                  <li key={i}>{id}</li>
                ))}
              </ul>
            ) : (
              <div className="text-muted">None</div>
            )}
          </div>
          <div>
            <span className="text-muted">In scope</span>
            <div className="font-medium">
              {data.alignment?.in_scope === true
                ? "Yes"
                : data.alignment?.in_scope === false
                ? "No"
                : "—"}
            </div>
          </div>
          {data.alignment?.reasons && data.alignment.reasons.length > 0 ? (
            <div>
              <span className="text-muted">Reasons</span>
              <ul className="mt-1 list-disc pl-5">
                {data.alignment.reasons.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      )}
    </Page>
  );
}
