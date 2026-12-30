import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, FileText } from "@/components/icons";
import { studioRequest } from "@/components/CodexSetup";

type ClaudeFile = {
  status: "none" | "imported" | "absent" | "current" | "outdated" | "dangling" | "manual" | "refused";
  version?: string;
  block?: string;
  file?: string;
  line?: string;
};
type Instructions = {
  target: string;
  version: string;
  status: "absent" | "current" | "outdated";
  block: string;
  exists: boolean;
  claude?: ClaudeFile;
  runtime?: {
    dedicated?: boolean;
    python: string;
    python_path: string;
    team_id: string | null;
    check_command?: string;
  };
};
type ClaudeAction = "install-claude" | "update-claude" | "remove-claude";
type Action = "preview" | "setup" | "install" | "update" | "remove" | ClaudeAction;

const statusLabel: Record<Instructions["status"], string> = {
  absent: "Ready to install",
  current: "Up to date",
  outdated: "Update available",
};
const button = "rr-focus min-h-10 rounded-control border border-border bg-surface px-3 py-2 text-sm font-semibold hover:bg-page disabled:opacity-50";

export function ProjectInstructions({ organization, onSetup }: { organization: string; onSetup: () => void }) {
  const [instructions, setInstructions] = useState<Instructions>();
  const [reviewed, setReviewed] = useState(false);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState<Action>();
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function request(action: Action) {
    if (busy || (action !== "preview" && (!instructions || !reviewed))) return;
    if ((action === "install" || action === "update") && !consent) return;
    const claudeAction = action.endsWith("-claude");
    if (action === "remove-claude" && !window.confirm("Remove the RealityRode import from this repository’s CLAUDE.md?")) return;
    if (action === "remove" && !window.confirm("Remove the RealityRode instructions block from this repository’s AGENTS.md?")) return;
    setReviewed(false);
    setConsent(false);
    setError("");
    setMessage("");
    setBusy(action);
    try {
      const result = await studioRequest<{ instructions: Instructions }>(organization, "project/instructions", {
        action,
        ...(action !== "preview" && { version: claudeAction ? instructions?.claude?.version : instructions?.version }),
      });
      setInstructions(result.instructions);
      setReviewed(action === "preview" || action === "setup" || (action === "install" && result.instructions.claude?.status === "absent"));
      setMessage(action === "install" ? "Instructions installed." : action === "update" ? "Instructions updated."
        : action === "remove" ? "RealityRode instructions removed."
        : action === "remove-claude" ? "Import removed from CLAUDE.md."
        : claudeAction ? "Claude Code will now read AGENTS.md in this checkout."
        : action === "setup" ? "Project Python and root team mapping are ready. Review the instructions below." : "");
      if (action === "setup") onSetup();
    } catch (err) {
      setInstructions(undefined);
      setError(err instanceof Error ? err.message : "");
    } finally {
      setBusy(undefined);
    }
  }

  const missingTarget = error.startsWith("REFUSE_TARGET");
  const action = instructions?.status === "outdated" ? "update" : "install";
  const runtime = instructions?.runtime;
  const checkCommand = runtime?.check_command || (!runtime?.dedicated ? "python -P -B -m pipeline.session_hook --help" : "");

  return <section id="project-instructions" aria-labelledby="project-instructions-heading" aria-busy={Boolean(busy)}
    className="rounded-xl border border-border bg-page p-4">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-tint text-accent-mid"><FileText size={19} /></span>
        <div className="min-w-0">
          <h3 id="project-instructions-heading" className="font-semibold">Project instructions</h3>
          <p className="mt-1 max-w-2xl text-sm leading-6 text-secondary">
            Set up a local Python environment and automatic team selection for the connected Git checkout. Add a RealityRode block to its <code>AGENTS.md</code> so compatible chat clients can find the workflow setup.
          </p>
        </div>
      </div>
      <button className={button} type="button" disabled={Boolean(busy)} onClick={() => void request("preview")}>
        {busy === "preview" ? "Loading preview…" : "Preview instructions"}
      </button>
    </div>
    {missingTarget ? <div role="alert" className="mt-4 rounded-control border border-warn/30 bg-warn-tint p-3 text-sm">
      <p className="font-semibold">Connect a local Git checkout</p>
      <p className="mt-1 leading-6 text-secondary">Set <code>target_repo.path</code> in the local organization manifest
        {" "}<code className="break-all">orgs/{organization}/org.yaml</code> to the full path of the checkout root, then preview again.</p>
    </div> : error && <p role="alert" className="mt-3 text-sm text-fail">
      {error.startsWith("REFUSE_STALE") ? "The project instructions or setup changed. Preview again to review the latest version." :
        error.startsWith("REFUSE_INSTRUCTIONS") ? "This instructions file could not be safely managed. Review the file in the connected checkout before trying again." :
        error.startsWith("REFUSE_RUNTIME_CONFLICT") ? "The existing Python environment failed verification. Ask the operator to inspect it and move it aside before retrying. Studio left the files untouched." :
        error.startsWith("REFUSE_RUNTIME") ? "Project Python setup did not finish. Check profile permissions and the Studio installation, then preview again to retry." :
        error.startsWith("REFUSE_ROUTE") ? "The checkout root could not be mapped to an eligible team. Review Team directories and preview instructions again to retry." :
        "Unable to confirm the result. Preview instructions to check the current state."}
    </p>}
    {instructions && <div className="mt-4 space-y-3 border-t border-border pt-4">
      <div>
        <p className="text-sm font-semibold">{statusLabel[instructions.status]}</p>
        <p className="mt-1 break-all font-mono text-xs text-secondary">{instructions.target}</p>
      </div>
      {reviewed && (!runtime?.dedicated || !runtime.team_id) && <div className="space-y-2 rounded-control border border-border bg-surface p-3">
        <p className="text-sm leading-6 text-secondary">
          Set up the private RealityRode Python environment and map the checkout root to a team. Review the resulting preview and apply any <code>AGENTS.md</code> changes separately below.
        </p>
        <button type="button" className={button} disabled={Boolean(busy)} onClick={() => void request("setup")}>
          Set up Python and team mapping
        </button>
      </div>}
      {runtime && <details open={runtime.dedicated} className="rounded-control border border-border bg-surface p-3">
        <summary className="rr-focus cursor-pointer text-sm font-semibold">Configure the session hook in your chat client</summary>
        <p className="mt-2 text-sm leading-6 text-secondary">
          {runtime.dedicated
            ? <>Configure the session hook to use this project’s dedicated RealityRode interpreter. The check below is ready to run from the checkout. It needs no <code>PYTHONPATH</code> setup.</>
            : <>Configure the session hook to use the installed RealityRode interpreter and set its <code>PYTHONPATH</code> to the value below. Use that interpreter in place of <code>python</code> when checking the hook.</>}
        </p>
        <dl className="mt-3 space-y-2 text-xs">
          <div>
            <dt className="font-semibold text-secondary">Python interpreter</dt>
            <dd className="mt-1 break-all font-mono">{runtime.python}</dd>
          </div>
          {!runtime.dedicated && <div>
            <dt className="font-semibold text-secondary">PYTHONPATH</dt>
            <dd className="mt-1 break-all font-mono">{runtime.python_path}</dd>
          </div>}
          {checkCommand && <div>
            <dt className="font-semibold text-secondary">Check the hook from the project checkout</dt>
            <dd className="mt-1 break-words font-mono">{checkCommand}</dd>
          </div>}
          <div>
            <dt className="font-semibold text-secondary">Team at the repository root</dt>
            <dd className="mt-1 break-words">{runtime.team_id || "No team mapped"}</dd>
          </div>
        </dl>
        <p className="mt-2 text-xs text-secondary">
          {!runtime.team_id && "You can also choose a team for this checkout root in Team directories. "}
          Subfolders can have their own team mappings.
        </p>
      </details>}
      {reviewed && <fieldset disabled={Boolean(busy)} className="min-w-0 space-y-3">
        <p className="text-sm text-secondary">
          {instructions.exists ? "The rest of AGENTS.md will be preserved." : "Installing will create AGENTS.md in this checkout."}
        </p>
        <div>
          <h4 className="text-xs font-semibold text-secondary">RealityRode instructions block</h4>
          <pre tabIndex={0} className="rr-focus mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-control border border-border bg-surface p-3 text-xs leading-5">{instructions.block}</pre>
        </div>
        {instructions.status !== "current" && <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="rr-focus mt-1 accent-accent" checked={consent} onChange={event => setConsent(event.target.checked)} />
          I reviewed this block and want to {action} it in this checkout.
        </label>}
        <div className="flex flex-wrap gap-2">
          {instructions.status !== "current" && <button type="button" disabled={!consent} onClick={() => void request(action)}
            className="rr-focus min-h-10 rounded-control bg-accent px-3 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {action === "install" ? "Install instructions" : "Update instructions"}
          </button>}
          {instructions.status !== "absent" && <button type="button" className={button} onClick={() => void request("remove")}>Remove block</button>}
        </div>
        <ClaudeImport state={instructions.claude} installed={instructions.status !== "absent"} request={action => void request(action)} />
      </fieldset>}
    </div>}
    {busy && busy !== "preview" && <p role="status" className="mt-3 text-sm text-secondary">
      {busy === "setup" ? "Setting up project Python and team mapping…" : "Applying your choice…"}
    </p>}
    {message && <p role="status" className="mt-3 text-sm font-medium text-pass">{message}</p>}
    <Link className="rr-focus mt-3 inline-flex items-center gap-1.5 text-sm font-semibold text-accent-mid hover:underline"
      to="/studio?tab=workflows#workflow-documents">Manage workflow document access <ArrowRight /></Link>
  </section>;
}

function ClaudeImport({ state, installed, request }: {
  state?: ClaudeFile; installed: boolean; request: (action: ClaudeAction) => void;
}) {
  if (!state || state.status === "none" || state.status === "imported") return null;
  const managed = state.status === "current" || state.status === "outdated" || state.status === "dangling";
  return <section aria-labelledby="claude-import-heading" className="space-y-2 rounded-control border border-border bg-surface p-3">
    <h4 id="claude-import-heading" className="text-sm font-semibold">Claude Code and CLAUDE.md</h4>
    <p className="text-sm leading-6 text-secondary">
      {state.status === "current" ? <>This checkout’s <code>CLAUDE.md</code> imports <code>AGENTS.md</code>, so Claude Code reads these instructions.</>
        : state.status === "outdated" ? <>The RealityRode import in <code>CLAUDE.md</code> has an update.</>
        : state.status === "dangling" ? <><code>CLAUDE.md</code> still imports <code>AGENTS.md</code>, but that file is gone. Install the instructions again or remove the import.</>
        : state.status === "refused" ? <>Studio could not safely manage <code>CLAUDE.md</code>. Check it for an unclosed code block or HTML tag, an edited RealityRode block or a linked file, then preview again.</>
        : state.status === "manual" ? <>Claude Code skips <code>AGENTS.md</code> because this checkout has <code>{state.file}</code>. Add <code>{state.line}</code> on its own line in that file.</>
        : <>Claude Code skips <code>AGENTS.md</code> because this checkout has a <code>CLAUDE.md</code> that doesn’t import it. {installed
          ? "Studio can add the block below. The rest of the file stays the same."
          : "Install the instructions first, then add the import."}</>}
    </p>
    {state.block && (state.status === "absent" || state.status === "outdated") && <pre tabIndex={0} className="rr-focus overflow-auto whitespace-pre-wrap break-words rounded-control border border-border bg-page p-3 text-xs leading-5">{state.block}</pre>}
    <div className="flex flex-wrap gap-2">
      {installed && (state.status === "absent" || state.status === "outdated") && <button type="button" className={button}
        onClick={() => request(state.status === "absent" ? "install-claude" : "update-claude")}>
        {state.status === "absent" ? "Add import to CLAUDE.md" : "Update import"}
      </button>}
      {managed && <button type="button" className={button} onClick={() => request("remove-claude")}>Remove import</button>}
    </div>
  </section>;
}
