import { useEffect, useRef, useState } from "react";
import { Drawer } from "@/components/ui";
import {
  packFileName, readPackFile, requestPack, serializePackFile,
  type PackApplied, type PackExport, type PackImportItem, type PackKind, type PackPreview,
} from "@/lib/organizationPack";

export type PackReviewTarget = { action: "import" } | { action: "export"; kind: PackKind; id: string };

const primaryButton = "rr-focus rounded-control bg-accent px-3 py-2 text-sm font-semibold text-white disabled:opacity-50";
const secondaryButton = "rr-focus rounded-control border border-border bg-surface px-3 py-2 text-sm font-semibold hover:bg-page disabled:opacity-50";

function PackError({ message }: { message: string }) {
  return <p role="alert" className="break-words rounded-control border border-fail/30 bg-fail-tint p-3 text-sm text-fail">{message}</p>;
}

function PackWarnings({ warnings }: { warnings: string[] }) {
  return warnings.length > 0 && <ul aria-label="Pack warnings"
    className="list-disc space-y-1 break-words rounded-control border border-warn/30 bg-page py-3 pl-8 pr-3 text-sm text-warn">
    {warnings.map((warning, index) => <li key={index}>{warning}</li>)}
  </ul>;
}

type ReviewedItem = PackExport["pack"]["items"][number] & Partial<Pick<PackImportItem, "action" | "target_id">>;

function PackItems({ items }: { items: ReviewedItem[] }) {
  return <ul className="space-y-2">
    {items.map(item => (
      <li key={`${item.kind}:${item.id}`} className="min-w-0 rounded-control border border-border bg-page">
        <details>
          <summary className="rr-focus cursor-pointer break-words px-3 py-2 text-sm">
            <span className="font-semibold capitalize">{item.kind}</span>
            {" · "}<span className="font-mono">{item.id}</span>
            {item.action && <span className="text-secondary">
              {" · "}{item.action === "rename" ? <>Rename to <span className="font-mono">{item.target_id}</span></>
                : item.action === "reuse" ? "Reuse existing" : "Create"}
            </span>}
            {" · "}<span className="text-accent-mid">View source</span>
          </summary>
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words border-t border-border p-3 text-xs">{item.markdown}</pre>
        </details>
      </li>
    ))}
  </ul>;
}

function ExportPack({ organization, kind, id }: { organization: string; kind: PackKind; id: string }) {
  const [result, setResult] = useState<PackExport>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    requestPack(organization, { action: "export", kind, id }, controller.signal).then(pack => {
      if (!controller.signal.aborted) setResult(pack);
    }).catch(err => {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "The pack could not be prepared.");
    });
    return () => controller.abort();
  }, [organization, kind, id, attempt]);

  function download() {
    if (!result) return;
    let json: string;
    try {
      json = serializePackFile(result.pack);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The pack could not be downloaded.");
      return;
    }
    const blob = new Blob([json], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = packFileName(id);
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30_000);
  }

  if (error) return <div className="space-y-3">
    <PackError message={error} />
    <button type="button" className={secondaryButton} onClick={() => {
      setError("");
      setResult(undefined);
      setAttempt(attempt + 1);
    }}>Retry</button>
  </div>;
  if (!result) return <p role="status" className="text-sm text-secondary">Preparing the pack…</p>;
  return <div className="space-y-4">
    <p className="text-sm text-secondary">Review the included definitions before downloading. Share the file only with people authorized to see its contents.</p>
    {kind === "organization" && <p className="text-sm text-secondary">Review the portable team rosters, workflows, roles, policies, and required procedures.</p>}
    {(kind === "organization" || kind === "team" || kind === "workflow") && <p className="text-sm text-secondary">
      Access settings stay with the source organization. Managed path assignments travel with workflows and require approval in the destination project.
    </p>}
    <PackWarnings warnings={result.warnings} />
    <PackItems items={result.pack.items} />
    <button type="button" className={primaryButton} onClick={download}>Download JSON pack</button>
  </div>;
}

function ImportPack({ organization, organizationName, lockClose, onApplied, onWorkflows }: {
  organization: string;
  organizationName: string;
  lockClose: (locked: boolean) => void;
  onApplied: (result: PackApplied) => void;
  onWorkflows: () => void;
}) {
  const [file, setFile] = useState<File>();
  const [review, setReview] = useState<{ content: string; preview: PackPreview; pathsApproved: boolean }>();
  const [result, setResult] = useState<PackApplied>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState<"preview" | "apply">();
  const operation = useRef<AbortController | null>(null);
  useEffect(() => () => operation.current?.abort(), []);
  const pathScopes = review?.preview.path_scopes;
  const needsPathApproval = Boolean(pathScopes?.length);

  async function run(action: "preview" | "apply") {
    if (operation.current || !file) return;
    if (action === "apply" && (!review || (needsPathApproval && !review.pathsApproved))) return;
    const controller = new AbortController();
    operation.current = controller;
    setPending(action);
    setError("");
    lockClose(action === "apply");
    try {
      if (action === "preview") {
        setReview(undefined);
        const content = await readPackFile(file);
        if (controller.signal.aborted) return;
        const preview = await requestPack(organization, { action, content }, controller.signal);
        if (!controller.signal.aborted) setReview({ content, preview, pathsApproved: false });
      } else if (review) {
        const applied = await requestPack(organization,
          { action, content: review.content, token: review.preview.token,
            ...(needsPathApproval && review.pathsApproved ? { confirm_paths: true } : {}) }, controller.signal);
        if (controller.signal.aborted) return;
        setResult(applied);
        onApplied(applied);
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      setReview(undefined);
      setError(err instanceof Error ? err.message : "The pack request could not be completed.");
    } finally {
      operation.current = null;
      if (!controller.signal.aborted) {
        setPending(undefined);
        lockClose(false);
      }
    }
  }

  if (result) {
    const hasRole = result.items.some(item => item.kind === "role");
    return <div className="space-y-4">
      <p role="status" className="text-sm font-semibold text-pass">Pack import complete.</p>
      <PackWarnings warnings={result.warnings} />
      <PackItems items={result.items} />
      {hasRole && <div className="space-y-3 rounded-control border border-border bg-page p-3 text-sm">
        <p>To use an imported role in another workflow, open the workflow for editing. In <strong>Edit visually → Handoffs</strong>, choose the role for a step, then check the changes and stage the proposal.</p>
        <p className="text-secondary">For a team with fixed membership, add the role to its roster first.</p>
        <button type="button" className={secondaryButton} onClick={onWorkflows}>Open Workflows</button>
      </div>}
    </div>;
  }

  return <div className="space-y-4">
    <p className="break-words text-sm text-secondary">This import merges definitions into <strong>{organizationName}</strong>.</p>
    <label className="flex flex-col gap-2 text-sm font-semibold">
      Choose a JSON pack
      <span className="text-xs font-normal text-secondary">Organization packs up to 2 MiB. Other packs up to 256 KiB.</span>
      <input type="file" accept=".json,application/json" disabled={Boolean(pending)}
        className="rr-focus max-w-full rounded-control border border-border bg-page p-2 text-sm font-normal"
        onChange={event => {
          setFile(event.currentTarget.files?.[0]);
          setReview(undefined);
          setError("");
        }} />
    </label>
    {error && <PackError message={error} />}
    {pending && <p role="status" className="text-sm text-secondary">{pending === "preview" ? "Checking the pack…" : "Applying the import…"}</p>}
    {review ? <>
      <p className="text-sm text-secondary">Review each item and its destination ID before applying the import.</p>
      {review.preview.items.some(item => item.kind === "workflow" || item.kind === "team") &&
        <p className="text-sm text-secondary">Configure access to imported workflows and teams in the destination organization.</p>}
      <PackWarnings warnings={review.preview.warnings} />
      <PackItems items={review.preview.items} />
      {needsPathApproval && <fieldset className="space-y-2 rounded-control border border-border bg-page p-3 text-sm">
        <legend className="px-1 font-semibold">Managed path assignments</legend>
        <ul className="list-disc space-y-1 break-words pl-5">
          {pathScopes?.map((scope, index) => <li key={index} className="whitespace-pre-wrap">{scope}</li>)}
        </ul>
        <label className="flex items-start gap-2">
          <input type="checkbox" checked={review.pathsApproved} disabled={Boolean(pending)}
            onChange={event => setReview({ ...review, pathsApproved: event.currentTarget.checked })} />
          I approve these path assignments in the destination project
        </label>
      </fieldset>}
      <button type="button" className={primaryButton} disabled={Boolean(pending) || (needsPathApproval && !review.pathsApproved)}
        onClick={() => void run("apply")}>Apply import</button>
    </> : <button type="button" className={primaryButton} disabled={!file || Boolean(pending)} onClick={() => void run("preview")}>Preview import</button>}
  </div>;
}

export function PackReview({ target, organization, organizationName, onClose, onApplied, onWorkflows }: {
  target: PackReviewTarget;
  organization: string;
  organizationName: string;
  onClose: () => void;
  onApplied: (result: PackApplied) => void;
  onWorkflows: () => void;
}) {
  const applying = useRef(false);
  return <Drawer open title={target.action === "export"
    ? (target.kind === "organization" ? "Review organization pack" : "Review pack for export") : "Import pack"}
    subtitle={organizationName} onClose={() => { if (!applying.current) onClose(); }}>
    {target.action === "export" ? <ExportPack organization={organization} kind={target.kind} id={target.id} />
      : <ImportPack organization={organization} organizationName={organizationName} lockClose={locked => { applying.current = locked; }}
        onApplied={onApplied} onWorkflows={onWorkflows} />}
  </Drawer>;
}
