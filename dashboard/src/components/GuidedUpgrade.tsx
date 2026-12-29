import { useEffect, useRef, useState } from "react";
import { applyGuidedUpgrade, previewGuidedUpgrade } from "@/lib/api";
import { hasManagedPlanReview } from "@/lib/projectWizard";
import { TeamReview } from "./ProjectWizard";

type Preview = Extract<Awaited<ReturnType<typeof previewGuidedUpgrade>>, {status: "available"}>;
const button = "rr-focus inline-flex min-h-10 items-center justify-center rounded-control border border-border px-3 py-2 text-sm font-semibold disabled:opacity-50";

export function GuidedUpgrade({ organization, teamId, onApplied }: {
  organization: string;
  teamId: string;
  onApplied: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const applying = useRef(false);
  const [preview, setPreview] = useState<Preview>();
  const [checking, setChecking] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void previewGuidedUpgrade(organization, teamId, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (result.status === "available" && result.version && hasManagedPlanReview(result.plan)) {
        setPreview(result);
        setError("");
      } else if (result.status === "unavailable" || result.status === "current") {
        setPreview(undefined);
        setError("");
      } else {
        throw new Error("The server returned an incomplete review.");
      }
    }).catch(err => {
      if (controller.signal.aborted) return;
      setPreview(undefined);
      setError(err instanceof Error ? err.message : "The preview request failed.");
    }).finally(() => {
      if (!controller.signal.aborted) setChecking(false);
    });
    return () => controller.abort();
  }, [organization, teamId, attempt]);

  async function apply() {
    const current = dialog.current;
    if (!preview || !current || applying.current || checking || error) return;
    applying.current = true;
    setBusy(true);
    try {
      await applyGuidedUpgrade(organization, teamId, preview.version);
      if (!current.isConnected) return;
      current.close();
      setPreview(undefined);
      onApplied();
    } catch (err) {
      if (!current.isConnected) return;
      current.close();
      setPreview(undefined);
      setError(err instanceof Error ? err.message : "The upgrade could not be applied.");
    } finally {
      applying.current = false;
      if (current.isConnected) setBusy(false);
    }
  }

  return <>
    {error && <section className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface p-3">
      <p role="alert" className="min-w-0 break-words text-sm text-fail">Could not prepare the managed workflow upgrade. {error}</p>
      <button className={button} type="button" disabled={checking} onClick={() => {
        setChecking(true);
        setAttempt(value => value + 1);
      }}>{checking ? "Refreshing…" : "Retry upgrade preview"}</button>
    </section>}
    {preview && <>
      <button type="button" aria-haspopup="dialog" onClick={() => dialog.current?.showModal()}
        className={button + " bg-surface hover:bg-page"}>Review managed workflow upgrade</button>
      <dialog ref={dialog} aria-labelledby="guided-upgrade-title"
        className="m-auto w-[min(43rem,calc(100vw-1.5rem))] max-w-none overflow-hidden rounded-2xl border border-border bg-surface text-sm text-fg shadow-xl backdrop:bg-black/40"
        onCancel={event => { if (applying.current) event.preventDefault(); }}>
        <div className="flex max-h-[92dvh] flex-col">
          <header className="shrink-0 border-b border-border px-4 py-3 sm:px-6 sm:py-4">
            <h2 id="guided-upgrade-title" className="text-lg font-semibold">Review managed workflow upgrade</h2>
          </header>
          <div className="min-h-0 space-y-4 overflow-y-auto overscroll-contain bg-page p-4 sm:p-6">
            <p className="text-secondary">The upgrade adds message permissions for managed runs and updates the team’s role and policy tags. New chats in the project folder use the session workflow automatically. Existing chats may require re-admission to load the updated tags.</p>
            <TeamReview plan={preview.plan} />
          </div>
          <footer className="flex shrink-0 flex-wrap justify-between gap-2 border-t border-border p-3 sm:px-6">
            <button className={button} type="button" disabled={busy} onClick={() => dialog.current?.close()}>Cancel</button>
            <button className={button + " bg-accent text-white"} type="button" disabled={busy || checking} onClick={apply}>
              {busy ? "Applying upgrade…" : "Apply upgrade"}
            </button>
          </footer>
        </div>
      </dialog>
    </>}
  </>;
}
