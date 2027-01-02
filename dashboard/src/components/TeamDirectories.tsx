import { useEffect, useEffectEvent, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, ListTree, X } from "@/components/icons";
import { ProjectInstructions } from "@/components/ProjectInstructions";
import { isAuthoringAvailable, listTeamDirectories, saveTeamDirectories } from "@/lib/api";
import type { TeamGroup } from "@/lib/teamMap";
import { useTeamScope } from "@/lib/teamScope";

const control = "rr-focus min-h-10 rounded-control border border-border bg-surface px-3 py-2 text-sm text-fg";
const button = `${control} inline-flex items-center justify-center gap-1.5 font-semibold hover:bg-page disabled:opacity-50`;

type DirectoryRow = { id: number; path: string };
type SavedDirectories = { version: string; paths: string[]; repository: string };

function savedDirectories(result: Awaited<ReturnType<typeof listTeamDirectories>>, teamId: string): SavedDirectories {
  return { version: result.version, paths: result.teams[teamId] ?? [], repository: result.repositories?.[teamId] ?? "" };
}

function DirectoryEditor({ team, mappingRevision }: { team: TeamGroup; mappingRevision: number }) {
  const nextId = useRef(0);
  const lastLoad = useRef<{ reload: number; mappingRevision: number } | undefined>(undefined);
  const [saved, setSaved] = useState<SavedDirectories>();
  const [incoming, setIncoming] = useState<SavedDirectories>();
  const [rows, setRows] = useState<DirectoryRow[]>([]);
  const [repository, setRepository] = useState("");
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const paths = rows.map(row => row.path.trim()).filter(Boolean);
  const changed = saved && (repository.trim() !== saved.repository || paths.length !== saved.paths.length
    || paths.some((path, index) => path !== saved.paths[index]));
  const applySaved = useEffectEvent((directories: SavedDirectories, preserveEdits: boolean) => {
    setError("");
    if (preserveEdits && changed) {
      if (directories.repository === saved?.repository && directories.paths.length === saved.paths.length
          && directories.paths.every((path, index) => path === saved.paths[index])) {
        setSaved(directories);
        setIncoming(undefined);
      } else {
        setIncoming(directories);
      }
      return;
    }
    setIncoming(undefined);
    setSaved(directories);
    setRepository(directories.repository);
    setRows((directories.paths.length ? directories.paths : [""]).map(path => ({ id: nextId.current++, path })));
  });

  useEffect(() => {
    const previous = lastLoad.current;
    if (busy || (previous?.reload === reload && previous.mappingRevision === mappingRevision)) return;
    let active = true;
    const load = { reload, mappingRevision };
    listTeamDirectories().then(result => {
      if (!active) return;
      lastLoad.current = load;
      applySaved(savedDirectories(result, team.id), previous?.reload === reload);
    }).catch(err => {
      if (!active) return;
      lastLoad.current = load;
      setError(err instanceof Error ? err.message : "Unable to load team directories.");
    });
    return () => { active = false; };
  }, [team.id, reload, mappingRevision, busy]);

  function reloadSaved() {
    setSaved(undefined);
    setIncoming(undefined);
    setError("");
    setMessage("");
    setReload(count => count + 1);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || incoming || !saved || !changed) return;
    if (!paths.length && !window.confirm(`Remove all directory assignments for ${team.name}? New chats in these folders will stop automatically selecting this team.`)) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await saveTeamDirectories({
        team_id: team.id, directories: paths, version: saved.version, repository: paths.length ? repository.trim() : "",
      });
      const directories = savedDirectories(result, team.id);
      setSaved(directories);
      setRepository(directories.repository);
      setRows(directories.paths.map((path, index) => ({ id: rows[index]?.id ?? nextId.current++, path })));
      setMessage(directories.paths.length ? "Team directories saved." : "All directory assignments removed.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to save team directories.");
    } finally {
      setBusy(false);
    }
  }

  if (!saved) return error ? <div className="mt-4 flex flex-wrap items-center gap-3">
    <p role="alert" className="text-sm text-fail">{error}</p>
    <button className={button} type="button" onClick={reloadSaved}>Try again</button>
  </div> : <p role="status" className="mt-4 text-sm text-secondary">Loading directory assignments…</p>;

  return <form onSubmit={submit} aria-busy={busy} className="mt-5">
    <fieldset disabled={busy} className="min-w-0 space-y-3">
      <legend className="mb-2 text-sm font-semibold">Directory paths</legend>
      {rows.length === 0 && <p className="text-sm text-secondary">No directory paths in this list.</p>}
      {rows.map((row, index) => <div key={row.id} className="flex items-end gap-2">
        <label className="min-w-0 flex-1 text-xs font-medium text-secondary">Directory {index + 1}
          <input className={`${control} num mt-1 block w-full`} value={row.path} maxLength={4096}
            placeholder="D:\Projects\MyProject" spellCheck={false} autoComplete="off" autoCapitalize="none"
            onChange={event => {
              const path = event.target.value;
              setRows(items => items.map(item => item.id === row.id ? { ...item, path } : item));
              setMessage("");
            }} />
        </label>
        <button className={button} type="button" aria-label={`Remove directory ${index + 1}`} onClick={() => {
          setRows(items => items.filter(item => item.id !== row.id));
          setMessage("");
        }}><X /></button>
      </div>)}
      <label className="block text-xs font-medium text-secondary">Team Git checkout (optional)
        <input className={`${control} num mt-1 block w-full`} value={repository} maxLength={4096}
          placeholder="Use the organization default" spellCheck={false} autoComplete="off" autoCapitalize="none"
          onChange={event => { setRepository(event.target.value); setMessage(""); }} />
        <span className="mt-1 block font-normal leading-5">For a team with its own repository, enter the full path to its Git root. New local chats use this checkout or a registered worktree inside an assigned folder. Removing all folders also clears the checkout.</span>
      </label>
      <div className="flex flex-wrap justify-between gap-2 pt-2">
        <button className={button} type="button" onClick={() => {
          const id = nextId.current++;
          setRows(items => [...items, { id, path: "" }]);
          setMessage("");
        }}>Add directory</button>
        <button type="submit" className="rr-focus min-h-10 rounded-control bg-accent px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
          disabled={!changed || busy || Boolean(incoming) || (!paths.length && !saved.paths.length)}>{busy ? "Saving…" : "Save directories"}</button>
      </div>
    </fieldset>
    {incoming && <div role="status" className="mt-3 space-y-2 rounded-control border border-warn/30 bg-warn-tint p-3 text-sm">
      <p>Saved directories changed during project setup. Your edits are still in the fields above.</p>
      <p className="font-semibold">Current saved directories</p>
      {incoming.paths.length ? <ul className="list-inside list-disc break-all font-mono text-xs">
        {incoming.paths.map(path => <li key={path}>{path}</li>)}
      </ul> : <p>None</p>}
      <p className="break-all">Git checkout — {incoming.repository || "Organization default"}</p>
      <button type="button" className={button} onClick={() => {
        if (!changed || window.confirm("Reload saved directories and discard your unsaved changes?")) reloadSaved();
      }}>Reload saved directories</button>
    </div>}
    {error && <div className="mt-3 flex flex-wrap items-center gap-3">
      <p role="alert" className="text-sm text-fail">{error}</p>
      <button type="button" className={button} onClick={() => {
        if (!changed || window.confirm("Reload saved directories and discard your unsaved changes?")) reloadSaved();
      }}>Reload saved directories</button>
    </div>}
    {message && <p role="status" className="mt-3 text-sm font-medium text-pass">{message}</p>}
  </form>;
}

export function TeamDirectories() {
  const { groups, organizationId, preview, snapshot } = useTeamScope();
  const [query, setQuery] = useSearchParams();
  const [mappingRevision, setMappingRevision] = useState(0);
  if (!isAuthoringAvailable() || preview) return null;

  const selected = query.get("group");
  const team = selected ? groups.find(group => group.id === selected) : groups[0];

  return <section className="mb-5 rounded-2xl border border-border bg-surface p-5 shadow-sm sm:p-6" aria-labelledby="team-directories-heading">
    <div className="flex items-start gap-3">
      <span className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-tint text-accent-mid"><ListTree size={19} /></span>
      <div className="min-w-0">
        <h2 id="team-directories-heading" className="text-base font-semibold">Team directories</h2>
        <p className="mt-1 max-w-3xl text-sm leading-6 text-secondary">Assign local folders to a team for automatic role selection in new chats. With the session hook registered in your chat client, a chat uses the team assigned to its working directory or the nearest assigned parent folder.</p>
      </div>
    </div>
    {groups.length > 0 ? <div className="mt-5 max-w-2xl rounded-xl border border-border bg-page p-4">
      <label className="block text-sm font-semibold">Installed team
        <select className={`${control} mt-1 block w-full`} value={team?.id ?? ""} onChange={event => {
          const next = new URLSearchParams(query);
          next.set("group", event.target.value);
          setQuery(next);
        }}>
          {!team && <option value="" disabled>Select a team</option>}
          {groups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}
        </select>
      </label>
      <p className="mt-2 text-xs leading-5 text-secondary">Enter the full path to each folder on this computer.</p>
      {team && <DirectoryEditor key={`${organizationId}:${team.id}`} team={team} mappingRevision={mappingRevision} />}
    </div> : <div className="mt-4">
      {!snapshot.loaded || snapshot.refreshing ? <p role="status" className="text-sm text-secondary">Loading installed teams…</p>
        : snapshot.error && !snapshot.payload ? <button type="button" className={button} onClick={snapshot.refresh}>Retry loading teams</button>
        : <><p className="text-sm text-secondary">Create a team in this organization to assign its folders.</p>
          <Link className={`${button} mt-2`} to="/workflow?setup=team">New team <ArrowRight /></Link></>}
    </div>}
    {organizationId !== "default" && <div className="mt-5">
      <ProjectInstructions key={organizationId} organization={organizationId} onSetup={() => setMappingRevision(value => value + 1)} />
    </div>}
  </section>;
}
