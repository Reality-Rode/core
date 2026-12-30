import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Check, FolderOpen, LoaderCircle, Sparkles, X } from "lucide-react";
import { studioRequest } from "@/lib/studioRequest";
import { resolveModel, sourceLabel, type ModelSource } from "@/lib/modelSelection";
import { useAIConnections } from "./AIConnections";
import { ModelPicker } from "./ModelPicker";
import { hasManagedPlanReview, planRequest, projectPath, childFolder, wizardError, type ProjectPlan } from "@/lib/projectWizard";
import { suggestSetupId, validSetupId } from "@/lib/teamSetup";

const field = "rr-focus mt-1.5 block w-full min-w-0 rounded-control border border-border bg-surface px-3 py-2.5 text-sm font-normal text-fg";
const button = "rr-focus inline-flex min-h-10 items-center justify-center gap-2 rounded-control px-3 py-2 text-sm font-semibold disabled:opacity-50";
const primary = button + " bg-accent text-white hover:opacity-90";
const secondary = button + " border border-border bg-surface hover:bg-page";
const example = "I’m making a weekly newsletter for a community garden. Have someone gather updates, a writer draft the issue and an editor check facts. Get my approval before sending anything.";
const steps = ["Describe", "Folder", "Review"];
type Directory = { path: string; parent: string; folders: string[]; truncated: boolean };
type GeneratedTeam = { plan: ProjectPlan; source: ModelSource };
type Creation = { id: string; onboarding: { ready: boolean; error?: string } };

export function TeamReview({ plan }: { plan: ProjectPlan }) {
  const roles = new Map(plan.roles.map(role => [role.id, role]));
  const rules = new Map(plan.policies.map(policy => [policy.id, policy.name]));
  return <div className="space-y-4 [overflow-wrap:anywhere]">
    <div>
      <h3 className="text-lg font-semibold">{plan.team_name}</h3>
      <p className="text-sm text-secondary">{plan.workflow.name} · {plan.roles.length} {plan.roles.length === 1 ? "role" : "roles"} in order</p>
    </div>
    <ol className="divide-y divide-border rounded-xl border border-border bg-surface">
      {plan.workflow.steps.map((id, index) => {
        const role = roles.get(id)!;
        return <li key={id} className="flex items-start gap-3 p-4">
          <span className="grid size-7 shrink-0 place-items-center rounded-full bg-accent-tint text-sm font-semibold text-accent-mid">{index + 1}</span>
          <div className="min-w-0 space-y-1.5">
            <h4 className="font-semibold">{role.name}</h4>
            <p className="whitespace-pre-wrap text-secondary">{role.instructions}</p>
            <p><strong className="font-medium">{index === plan.workflow.steps.length - 1 ? "Final result" : "Hands off"}</strong> · {role.output_contract}</p>
            {!!role.required_ids.length && <p className="text-xs text-secondary">Follows {role.required_ids.map(rule => rules.get(rule)).join(", ")}</p>}
            <dl className="space-y-1 text-xs text-secondary">
              <div><dt className="inline font-medium">Role tags</dt>{" · "}<dd className="inline">{role.tags.join(", ") || "None"}</dd></div>
              <div><dt className="inline font-medium">Allowed knowledge tags</dt>{" · "}<dd className="inline">{role.allowed_tags.join(", ") || "None"}</dd></div>
            </dl>
          </div>
        </li>;
      })}
    </ol>
    <section className="space-y-2">
      <h3 className="font-semibold">Team policies</h3>
      {plan.policies.map(policy => <div key={policy.id} className="rounded-control border border-border bg-surface p-3">
        <h4 className="font-semibold">{policy.name}</h4>
        <p className="mt-1 whitespace-pre-wrap text-secondary">{policy.body}</p>
        <p className="mt-1 text-xs text-secondary"><strong className="font-medium">Policy tags</strong> · {policy.tags.join(", ") || "None"}</p>
      </div>)}
      <p className="text-xs leading-5 text-secondary">Every role must also protect credentials and get your approval before destructive actions.</p>
    </section>
    <section className="space-y-2">
      <h3 className="font-semibold">Managed workflow message permissions</h3>
      <p className="text-sm text-secondary">Messages are denied by default. Each listed route allows only the named message types in the direction shown, with a limit of 2 rounds and 4,096 bytes per message.</p>
      {plan.workflow.channels.length ? <ul className="divide-y divide-border rounded-control border border-border bg-surface">
        {plan.workflow.channels.map(route => <li key={`${route.from_step_id}/${route.to_step_id}`} className="space-y-1 p-3">
          <p className="font-medium">
            {roles.get(route.from_step_id)?.name} <span className="text-xs font-normal text-secondary">({route.from_step_id})</span>
            {" → "}
            {roles.get(route.to_step_id)?.name} <span className="text-xs font-normal text-secondary">({route.to_step_id})</span>
          </p>
          <p className="text-xs text-secondary">{route.kinds.join(", ")}</p>
        </li>)}
      </ul> : <p className="text-sm text-secondary">No routes are allowed.</p>}
    </section>
  </div>;
}

export function ProjectWizard({ onClose, onManual }: { onClose: () => void; onManual: () => void }) {
  const modal = useRef<HTMLDialogElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const request = useRef<AbortController | null>(null);
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [directory, setDirectory] = useState<Directory>();
  const [filter, setFilter] = useState("");
  const [parent, setParent] = useState("");
  const [customId, setCustomId] = useState<string>();
  const [team, setTeam] = useState<GeneratedTeam>();
  const [replacement, setReplacement] = useState<GeneratedTeam>();
  const plan = team?.plan;
  const [partial, setPartial] = useState<Creation>();
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [planFailed, setPlanFailed] = useState(false);
  const connections = useAIConnections("default", true);
  const [picked, setPicked] = useState<string | null>(null);
  const selection = resolveModel(connections.catalog, [], picked);
  const model = selection.model;
  const askClaude = model?.provider === "claude-code";
  const id = customId ?? suggestSetupId(name, true).slice(0, 80);
  const validId = validSetupId(id) && id !== "default";
  const folder = validId ? projectPath(parent, id) : "";
  const busy = Boolean(progress) || creating;

  useEffect(() => {
    const dialog = modal.current!;
    dialog.showModal();
    return () => { request.current?.abort(); dialog.close(); };
  }, []);
  useEffect(() => {
    content.current?.scrollTo(0, 0);
    content.current?.querySelector<HTMLElement>("[data-focus]")?.focus();
  }, [step, partial]);

  function go(index: number) {
    setError("");
    setStep(index);
  }

  async function run(label: string, action: (signal: AbortSignal) => Promise<void>) {
    if (request.current || creating) return;
    const controller = new AbortController();
    request.current = controller;
    setProgress(label);
    setError("");
    try { await action(controller.signal); }
    catch (err) { if (!controller.signal.aborted) setError(wizardError(err, model?.provider)); }
    finally {
      if (request.current === controller) {
        request.current = null;
        setProgress("");
      }
    }
  }

  function pick(path: string) {
    void run("Loading local folders…", async signal => {
      const next = await studioRequest<Directory>("default", "project/folder", { path }, signal);
      setDirectory(next);
      setFilter("");
      content.current?.scrollTo(0, 0);
    });
  }

  function pickModel(value: string) {
    setPicked(value);
    setPlanFailed(false);
    setError("");
  }

  function generate() {
    if (!model || connections.busy || !folder || !description.trim() || replacement) return;
    setPicked(selection.value);
    setPlanFailed(false);
    void run("Checking the project folder…", async signal => {
      await studioRequest("default", "project/folder", { path: parent.trim(), new_id: id }, signal);
      signal.throwIfAborted();
      setProgress(askClaude ? "Preparing your prompt…" : "Designing your team and checking the handoffs…");
      setPlanFailed(true);  // Cleared below. A failure offers copy and paste.
      const result = await studioRequest<GeneratedTeam>("default", "project/plan", planRequest(description, model), signal);
      signal.throwIfAborted();
      if (!hasManagedPlanReview(result.plan)) throw new Error("Generate the team again to review its tags and message permissions.");
      setPlanFailed(false);
      if (team) setReplacement(result);
      else setTeam(result);
      go(2);
      content.current?.scrollTo(0, 0);
    });
  }

  async function create() {
    if (busy || !folder || !plan || replacement || partial || step !== 2) return;
    setCreating(true);
    setError("");
    try {
      const result = await studioRequest<Creation>("default", "create-guided-project", {
        id, name: name.trim(), target_repo: folder, plan,
      });
      if (!result.onboarding?.ready) {
        setPartial(result);
        setCreating(false);
        return;
      }
      window.location.assign("/o/" + encodeURIComponent(result.id) + "/workflow?view=flow&setup=ready&group=" + encodeURIComponent(result.id));
    } catch (err) {
      setError(wizardError(err));
      setCreating(false);
    }
  }

  return <dialog ref={modal} aria-labelledby="wizard-title" className="m-auto w-[min(43rem,calc(100vw-1.5rem))] max-w-none overflow-hidden rounded-2xl border border-border bg-surface text-sm text-fg shadow-xl backdrop:bg-black/40"
    onCancel={e => {
      e.preventDefault();
      if (directory) {
        request.current?.abort();
        setDirectory(undefined);
        setError("");
      } else if (!creating) onClose();
    }}>
    <div className="flex max-h-[92dvh] flex-col">
      <header className="shrink-0 border-b border-border px-4 py-3 sm:px-6 sm:py-4">
        <div className="flex items-center justify-between">
          <h2 id="wizard-title" className="flex items-center gap-2 text-lg font-semibold"><Sparkles className="text-accent-mid" size={19} />New project with AI</h2>
          <button type="button" aria-label="Close project wizard" disabled={creating} onClick={onClose} className="rr-focus rounded-control p-2 hover:bg-page"><X size={18} /></button>
        </div>
        {!partial && <ol className="mt-3 grid grid-cols-3 gap-2 text-xs">
          {steps.map((title, index) => <li key={title} aria-current={step === index ? "step" : undefined}
            className={"flex items-center gap-1.5 border-t-2 pt-2 font-medium " + (step >= index ? "border-accent text-accent-mid" : "border-border text-muted")}>
            {step > index ? <Check size={14} /> : index + 1} {title}
          </li>)}
        </ol>}
      </header>
      <div ref={content} className="min-h-0 overflow-y-auto overscroll-contain bg-page p-4 sm:p-6">
        {partial ? <div role="status" className="space-y-3">
          <h3 className="font-semibold" data-focus tabIndex={-1}>Your team was saved. Finish connecting the folder.</h3>
          <p>{partial.onboarding?.error || "Review the project instructions to finish setup."}</p>
          <p>You don’t need to create this project again.</p>
        </div> : step === 0 ? <div className="space-y-5">
          <label className="block font-semibold">Project name
            <input data-focus className={field} maxLength={100} value={name} placeholder="Community garden" onChange={e => { setName(e.target.value); setCustomId(undefined); }} />
            <span className="mt-1 block text-xs font-normal text-secondary">We’ll create a separate organization with this name.</span>
          </label>
          <div>
            <label className="block font-semibold">What would you like your team to do?
              <textarea className={field} value={description} rows={5} maxLength={4000} placeholder="Describe the goal, the steps you have in mind and anything you want to approve yourself."
                onChange={e => { setDescription(e.target.value); setTeam(undefined); setReplacement(undefined); }} />
            </label>
            <div className="mt-2 flex items-center justify-between text-xs text-secondary">
              <button className="rr-focus rounded font-semibold text-accent-mid underline disabled:opacity-50" disabled={Boolean(description.trim())}
                onClick={() => { setDescription(example); setTeam(undefined); setReplacement(undefined); }}>Use an example</button>
              <span>{description.length} / 4000</span>
            </div>
          </div>
          <p className="text-sm leading-6 text-secondary">Your chosen model will propose roles, a workflow and policies. You’ll review them before anything is created. Leave out passwords and private details.</p>
          <button className="rr-focus text-sm font-semibold text-accent-mid underline" onClick={onManual}>Use a starter or connect an existing project</button>
        </div> : directory ? <div className="space-y-3">
          <h3 className="font-semibold">Choose a parent folder</h3>
          <div className="flex items-center gap-2">
            {directory.path && <button className={secondary} disabled={busy} onClick={() => pick(directory.parent)}><ArrowLeft size={15} />Up</button>}
            <span className="break-all font-medium">{directory.path || "Local drives"}</span>
          </div>
          {directory.folders.length > 8 && <input className={field} aria-label="Filter folders" placeholder="Filter folders" value={filter} onChange={e => setFilter(e.target.value)} />}
          <div className="max-h-[35dvh] divide-y divide-border overflow-auto rounded-control border border-border bg-surface">
            {directory.folders.filter(name => name.toLowerCase().includes(filter.toLowerCase())).map(name =>
              <button key={name} className="rr-focus flex min-h-11 w-full items-center gap-2 break-all px-3 py-2 text-left hover:bg-accent-tint"
                disabled={busy} onClick={() => pick(directory.path ? childFolder(directory.path, name) : name)}>
                <FolderOpen size={17} className="shrink-0 text-accent-mid" />{name}
              </button>)}
            {!directory.folders.some(name => name.toLowerCase().includes(filter.toLowerCase())) && <p className="p-4 text-secondary">No matching subfolders.</p>}
          </div>
          <p className="text-xs text-secondary">Only local folders are shown. {directory.truncated && "Showing the first 500 folders. Paste a full path to use another."}</p>
        </div> : step === 1 ? <div className="space-y-4">
          <div>
            <h3 className="font-semibold" data-focus tabIndex={-1}>Where should the project go?</h3>
            <p className="mt-1 text-secondary">Choose the parent folder. We’ll create a new folder inside it and leave its other files alone.</p>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <label className="min-w-44 flex-1 font-medium">Parent folder
              <input className={field} value={parent} onChange={e => setParent(e.target.value)} disabled={busy} placeholder="Choose or paste a folder path" spellCheck={false} />
            </label>
            <button className={secondary} disabled={busy} onClick={() => pick("")}><FolderOpen size={16} />Browse</button>
          </div>
          <label className="block font-medium">New folder name
            <input className={field} disabled={busy} value={id} onChange={e => setCustomId(e.target.value)} maxLength={80} spellCheck={false} />
            <span className="mt-1 block text-xs font-normal text-secondary">Also used in project links. Use lowercase letters, numbers and hyphens.</span>
          </label>
          {folder ? <p className="break-all rounded-control border border-border bg-surface p-3 text-sm">{folder}</p>
            : (parent || !validId) && <p role="alert" className="text-sm text-fail">{!validId ? "Choose a valid folder name other than default." : "Network shares aren’t supported. Browse or paste the full parent folder path."}</p>}
          {!plan && <div className="space-y-2 border-t border-border pt-3">
            <ModelPicker setup={connections} value={selection.value} onChange={pickModel}
              disabled={busy} unavailable={selection.unavailable} failed={planFailed && !busy} />
            {askClaude ? <p className="text-xs leading-5 text-secondary">The prompt includes your description. Your folder path and files stay here.</p>
              : model && <p className="text-xs leading-5 text-secondary">Generation sends your description to {sourceLabel(model)}. Folder paths and files stay on this computer.</p>}
          </div>}
        </div> : team && <div className="space-y-5">
          <div>
            <h3 data-focus tabIndex={-1} className="font-semibold">Review the AI proposal</h3>
            <p className="mt-1 text-xs text-secondary">{team.source.handoff ? "" : "Generated by "}{sourceLabel(team.source)}</p>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <ModelPicker setup={connections} value={selection.value} onChange={pickModel}
              disabled={busy} unavailable={selection.unavailable} failed={planFailed && !busy} />
            <button className={secondary} disabled={busy || connections.busy || !model || !folder || Boolean(replacement)}
              onClick={generate}>{askClaude ? "Ask Claude again" : "Generate again"}</button>
          </div>
          {model && !askClaude && <p className="text-xs leading-5 text-secondary">Generation sends your description to {sourceLabel(model)}.</p>}
          {replacement && <div className="space-y-3 rounded-control border border-border bg-page p-3">
            <h4 className="font-semibold">Replacement team</h4>
            <p className="text-xs text-secondary">{replacement.source.handoff ? "" : "Generated by "}{sourceLabel(replacement.source)}</p>
            <details>
              <summary className="rr-focus cursor-pointer text-sm font-medium">Review replacement</summary>
              <div className="mt-3"><TeamReview plan={replacement.plan} /></div>
            </details>
            <div className="flex flex-wrap gap-2">
              <button className={secondary} onClick={() => setReplacement(undefined)}>Keep current team</button>
              <button className={primary} onClick={() => { setTeam(replacement); setReplacement(undefined); }}>Use replacement</button>
            </div>
          </div>}
          <div className="rounded-control border border-border bg-surface p-3">
            <p className="break-words font-medium">{name.trim()}</p>
            <p className="mt-1 break-all text-xs text-secondary">{folder}</p>
            <p className="mt-2 text-xs text-secondary">{team.plan.policies.length} custom {team.plan.policies.length === 1 ? "policy" : "policies"} · 2 built-in safeguards</p>
          </div>
          <TeamReview plan={team.plan} />
          <section className="space-y-2 rounded-xl border border-border bg-surface p-4 text-sm">
            <h3 className="font-semibold">What happens when you create the project</h3>
            <p className="leading-6 text-secondary">This saves the team in a new organization and links it to the folder. We’ll set up local Git history, make an empty first commit, prepare Python and add local chat instructions in AGENTS.md. Nothing is pushed online.</p>
            <p className="leading-6 text-secondary">New chats in the folder automatically use the session workflow. The message permissions above govern routes within managed runs.</p>
          </section>
        </div>}
      </div>
      {error && <p role="alert" className="max-h-28 overflow-auto break-words border-t border-border bg-fail-tint px-5 py-3 text-sm text-fail">{error}</p>}
      {busy && <div role="status" className="flex items-center gap-2 border-t border-border px-5 py-3 text-sm"><LoaderCircle size={16} className="shrink-0 animate-spin" />{creating ? "Saving your team and connecting the project…" : progress}</div>}
      <footer className="flex shrink-0 items-center justify-between gap-2 border-t border-border px-4 py-3 sm:px-6">
        {partial ? <a className={primary} href={"/o/" + encodeURIComponent(partial.id) + "/settings#project-instructions"}>Finish setup</a> : directory ? <>
          <button className={secondary} disabled={busy} onClick={() => { setDirectory(undefined); setError(""); }}>Cancel</button>
          <button className={primary} disabled={busy || !directory.path} onClick={() => { setParent(directory.path); setDirectory(undefined); setError(""); }}>Use this folder</button>
        </> : <>
          <button className={secondary} disabled={busy} onClick={() => step ? go(step - 1) : onClose()}>
            {step > 0 && <ArrowLeft size={15} />}{step === 0 ? "Cancel" : "Back"}
          </button>
          {step === 0 ? <button className={primary} disabled={!name.trim() || !description.trim()} onClick={() => go(1)}>Choose folder <ArrowRight size={15} /></button>
            : step === 1 ? <button className={primary} disabled={busy || !folder || (!plan && (!model || connections.busy))}
              onClick={() => plan ? go(2) : generate()}>{plan ? "Review team" : askClaude ? "Ask Claude" : "Generate team"} <ArrowRight size={15} /></button>
              : <button className={primary} disabled={busy || Boolean(replacement)} onClick={create}>Create project</button>}
        </>}
      </footer>
    </div>
  </dialog>;
}
