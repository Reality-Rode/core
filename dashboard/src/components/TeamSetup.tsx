import { useEffect, useRef, useState, type FormEvent } from "react";
import { Building2, CodeXml, FileText, Gamepad2, Users, X } from "./icons";
import { createOrganization, createTeam, isAuthoringAvailable } from "@/lib/api";
import { displayName, type TeamGroup, type TeamMap } from "@/lib/teamMap";
import { organizationTemplates, suggestSetupId, teamSelection, teamWorkflowOptions, validSetupId, type StarterId } from "@/lib/teamSetup";

type Props = {
  mode: "team" | "organization";
  organization: string;
  map?: TeamMap;
  initialStarter?: StarterId;
  onClose: () => void;
  onTeamCreated: (team: TeamGroup) => void;
};

const inputClass = "rr-focus mt-1 block w-full rounded-control border border-border bg-surface px-3 py-2.5 text-sm font-normal text-fg";
const buttonClass = "rr-focus inline-flex min-h-10 items-center justify-center gap-1.5 rounded-control px-3 py-2 text-sm font-semibold disabled:opacity-50";
const choiceClass = "flex min-w-0 cursor-pointer items-start gap-2.5 rounded-control border border-border bg-surface px-3 py-2.5 text-sm has-checked:border-accent has-checked:bg-accent-tint";
const templateIcons = { empty: FileText, "base-software-dev": CodeXml, "game-dev-studio": Gamepad2 };

export function TeamSetup({ mode, organization, map, initialStarter, onClose, onTeamCreated }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [customId, setCustomId] = useState<string>();
  const [starter, setStarter] = useState<StarterId>(initialStarter ?? "empty");
  const [repo, setRepo] = useState("");
  const [workflowIds, setWorkflowIds] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [partial, setPartial] = useState<{ id: string; error?: string }>();

  const newOrg = mode === "organization";
  const id = customId ?? suggestSetupId(name, newOrg);
  const workflows = teamWorkflowOptions(map);
  const selected = teamSelection(map, workflowIds);
  const gameStarter = starter === "game-dev-studio";
  const onboardProject = newOrg && starter !== "empty" && Boolean(repo.trim());
  const title = newOrg ? "New organization" : "New team";
  const submitLabel = newOrg ? "Create organization" : "Create team";
  const Icon = newOrg ? Building2 : Users;

  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    nameInput.current?.focus();
    return () => modal.close();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || partial || !isAuthoringAvailable()) return;
    setError("");
    if (!name.trim()) return setError("Enter a name.");
    if (!validSetupId(id) || (newOrg && id === "default")) {
      return setError("Choose an available ID using lowercase letters, numbers and hyphens. Start with a letter or number.");
    }
    if (newOrg && gameStarter && !repo.trim()) return setError("Enter the root of an existing local Git checkout.");
    setBusy(true);
    try {
      if (newOrg) {
        const created = await createOrganization({
          id, name: name.trim(), template: starter, ...(onboardProject && { target_repo: repo.trim() }),
        });
        if (created.onboarding?.ready === false) {
          setPartial({ id: created.id, error: created.onboarding.error });
          setBusy(false);
          return;
        }
        const next = starter === "empty" ? "/workflow" : "/workflow?configure=team-directories";
        window.location.assign("/o/" + encodeURIComponent(created.id) + next);
      } else {
        const created = await createTeam({
          id, name: name.trim(), role_ids: selected.roleIds, workflow_ids: selected.workflowIds,
        });
        onTeamCreated(created.team);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : `Unable to create this ${mode}.`);
      setBusy(false);
    }
  }

  return <dialog ref={dialog} aria-labelledby="team-setup-title" aria-describedby="team-setup-description"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}
    className="m-auto w-[min(38rem,calc(100vw-1.5rem))] max-w-none overflow-hidden rounded-2xl border border-border bg-surface text-sm text-fg shadow-xl backdrop:bg-black/40">
    <form onSubmit={submit} aria-busy={busy} className="flex max-h-[90dvh] flex-col">
      <header className="flex items-start justify-between gap-2 border-b border-border px-4 py-4 sm:px-6">
        <div className="min-w-0">
          <h2 id="team-setup-title" className="flex items-center gap-2 text-lg font-semibold">
            <Icon className="text-accent-mid" size={19} />{title}
          </h2>
          <p id="team-setup-description" className="mt-1 break-words text-sm text-secondary">
            {newOrg ? "Create an isolated organization. A starter gives it its own copy of the starter’s workflows, roles and policies."
              : <>Group workflows inside <strong className="font-semibold text-fg">{organization}</strong>. They determine the team’s roles and policies.</>}
          </p>
        </div>
        <button type="button" onClick={onClose} disabled={busy}
          className={buttonClass + " shrink-0 text-secondary hover:bg-page"} aria-label="Close setup"><X /></button>
      </header>

      {partial ? <div role="status" className="min-h-0 space-y-2 overflow-y-auto border-t border-border bg-warn-tint px-4 py-5 sm:px-6">
        <h3 className="font-semibold">Organization created. Project setup needs attention.</h3>
        {partial.error && <p className="break-words text-sm text-secondary">{partial.error}</p>}
        <p className="text-sm text-secondary">Open the new organization’s project settings, preview the instructions and finish the remaining steps there.</p>
      </div> : <fieldset disabled={busy} className="min-h-0 min-w-0 space-y-5 overflow-y-auto overscroll-contain bg-page px-4 py-5 sm:px-6">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="min-w-0 font-semibold">Name
            <input ref={nameInput} required maxLength={100} className={inputClass} value={name} onChange={event => setName(event.target.value)}
              placeholder={newOrg ? "e.g. Northstar Studio" : "e.g. Gameplay"} />
          </label>
          <label className="min-w-0 font-semibold">ID
            <input required maxLength={128} className={inputClass + " num"} value={id} onChange={event => setCustomId(event.target.value)}
              aria-describedby="team-setup-id-hint" pattern="[a-z0-9][a-z0-9\-]*" autoCapitalize="none" spellCheck={false} />
            <span id="team-setup-id-hint" className="mt-1 block text-xs font-normal text-secondary">Used in links. Lowercase letters, numbers and hyphens.</span>
          </label>
        </div>
        {newOrg ? <>
          <fieldset className="min-w-0">
            <legend className="mb-2 font-semibold">Starting point</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {organizationTemplates.map(item => {
                const StarterIcon = templateIcons[item.id];
                return <label key={item.id} className={choiceClass + (item.id === "empty" ? " sm:col-span-2" : "")}>
                  <input className="rr-focus mt-1 accent-accent" type="radio" name="starter" value={item.id}
                    checked={item.id === starter} onChange={() => setStarter(item.id)} />
                  <span className="min-w-0 space-y-1">
                    <span className="flex items-center gap-1.5 font-semibold"><StarterIcon className="text-accent-mid" />{item.name}</span>
                    <span className="block text-xs leading-5 text-secondary">{item.description}</span>
                  </span>
                </label>;
              })}
            </div>
          </fieldset>
          {starter !== "empty" && <label className="block font-semibold">Local Git checkout root{!gameStarter && " (optional)"}
            <input required={gameStarter} maxLength={4096} className={inputClass + " num"} value={repo} onChange={event => setRepo(event.target.value)}
              placeholder="e.g. D:\Projects\MyGame" autoCapitalize="none" spellCheck={false} aria-describedby="team-setup-repo-hint" />
            <span id="team-setup-repo-hint" className="mt-1 block text-xs font-normal text-secondary">
              Use the full path to a local Git checkout.{gameStarter && " Make an initial commit before starting a studio chat."}
            </span>
          </label>}
          {onboardProject && <p className="rounded-control border border-border bg-surface p-3 text-sm leading-6 text-secondary">
            Creating the organization also sets up a private RealityRode Python environment, maps the checkout root to the starter team for new chats, and installs a managed block in the checkout’s <code>AGENTS.md</code>.
          </p>}
        </> : <>
          <fieldset className="min-w-0">
            <legend className="mb-1 font-semibold">Workflows (optional)</legend>
            {workflows.length ? <>
              <p className="mb-2 text-xs text-secondary">Choose any workflows from {organization} to add now. You can also create an empty team and add workflows later in Studio.</p>
              <div className="grid gap-2 sm:grid-cols-2">
                {workflows.map(workflow => <label key={workflow.id} className={choiceClass}>
                  <input type="checkbox" className="rr-focus mt-1 accent-accent" checked={workflowIds.includes(workflow.id)}
                    onChange={event => {
                      const checked = event.target.checked;
                      setWorkflowIds(ids => checked ? [...ids, workflow.id] : ids.filter(id => id !== workflow.id));
                    }} />
                  <span className="min-w-0 break-words font-medium">{displayName(workflow.id)}</span>
                </label>)}
              </div>
            </> : <p className="text-sm text-secondary">This organization has no workflows available yet. You can create an empty team and add workflows later in Studio.</p>}
          </fieldset>
          {!!selected.workflowIds.length && <div className="grid gap-3 rounded-xl border border-border bg-surface p-3 sm:grid-cols-2">
            <div className="min-w-0">
              <h3 className="font-semibold">{selected.roleIds.length} {selected.roleIds.length === 1 ? "role" : "roles"} from selected workflows</h3>
              <p className="mt-1 break-words text-xs leading-5 text-secondary">{selected.roleIds.map(displayName).join(", ")}</p>
            </div>
            <div className="min-w-0">
              <h3 className="font-semibold">{selected.policyIds.length} {selected.policyIds.length === 1 ? "policy" : "policies"} from these roles</h3>
              {selected.policyIds.length > 0 &&
                <p className="mt-1 break-words text-xs leading-5 text-secondary">{selected.policyIds.map(displayName).join(", ")}</p>}
            </div>
          </div>}
        </>}
      </fieldset>}
      {error && <p role="alert" className="max-h-28 overflow-auto break-words border-t border-border bg-fail-tint px-4 py-3 text-xs text-fail sm:px-6">{error}</p>}
      <footer className="flex flex-wrap justify-end gap-2 border-t border-border px-4 py-3 sm:px-6">
        <button type="button" className={buttonClass + " border border-border text-secondary hover:bg-page"} onClick={onClose} disabled={busy}>
          {partial ? "Close" : "Cancel"}
        </button>
        {partial ? <a href={`/o/${encodeURIComponent(partial.id)}/settings#project-instructions`}
          className={buttonClass + " bg-accent text-white"}>Open project settings</a>
          : <button type="submit" className={buttonClass + " bg-accent text-white"} disabled={busy}>
            {busy ? (onboardProject ? "Setting up project…" : "Creating…") : submitLabel}
          </button>}
      </footer>
    </form>
  </dialog>;
}
