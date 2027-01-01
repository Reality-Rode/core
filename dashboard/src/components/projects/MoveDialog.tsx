import { useEffect, useRef, useState, type FormEvent } from "react";
import { featureTitles } from "@/lib/featureUse";
import { countWords, MAX_NAME, projectName, type Board, type SaveChange, type SaveResult } from "@/lib/projectBoard";
import { buttonClass, fieldClass, primaryClass } from "./shared";
import { useSaving } from "./useBoardActions";

export function FeatureOptions({ board, exclude }: { board: Board; exclude?: string }) {
  const titles = featureTitles(board.features.filter(f => f.id !== exclude));
  return <>{board.projects.map(project => {
    const features = board.features.filter(feature => feature.project_id === project.id && feature.id !== exclude);
    return features.length > 0 && <optgroup key={project.id} label={projectName(project)}>
      {features.map(feature => <option key={feature.id} value={feature.id}>{titles.get(feature.id)}</option>)}
    </optgroup>;
  })}</>;
}

type Destination = "existing" | "new" | "unsorted";

export function MoveDialog({ board, keys, from, save, onClose }: {
  board: Board;
  keys: string[];
  // The feature the items are in now; absent for Unsorted.
  from?: string;
  save: SaveChange;
  onClose: (moved?: SaveResult & { count: number }) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const others = board.features.filter(feature => feature.id !== from);
  const [destination, setDestination] = useState<Destination>(others.length ? "existing" : "new");
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const nameInput = useRef<HTMLInputElement>(null);
  const moveButton = useRef<HTMLButtonElement>(null);
  const saving = useSaving();
  const chosen = others.some(feature => feature.id === target) ? target : "";
  const ready = keys.length > 0 && (destination === "unsorted" || (destination === "new" ? name.trim() : chosen));

  useEffect(() => {
    const element = dialog.current;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    element?.showModal();
    return () => {
      element?.close();
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || saving) return;
    setBusy(true);
    setError("");
    const result = await save(destination === "new"
      ? { action: "create", name: name.trim(), items: keys }
      : { action: "move", items: keys, feature_id: destination === "unsorted" ? null : chosen });
    setBusy(false);
    if (result.error) {
      setError(result.error);
      // The field keeps what was typed; the button is enabled again after this render.
      setTimeout(() => (nameInput.current ?? moveButton.current)?.focus());
    } else onClose({ ...result, count: keys.length, featureId: result.featureId ?? (destination === "existing" ? chosen : undefined) });
  }

  const choice = (value: Destination, label: string) => <label className="flex min-h-11 items-center gap-2 text-sm">
    <input type="radio" name="destination" className="rr-focus" checked={destination === value}
      onChange={() => setDestination(value)} />{label}
  </label>;

  return <dialog ref={dialog} aria-labelledby="move-title"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}
    onClose={() => { if (!dialog.current?.open) onClose(); }}
    className="m-auto max-h-[calc(100dvh-2rem)] w-[min(28rem,calc(100vw-2rem))] overflow-y-auto rounded-control border border-border bg-surface p-4 text-fg shadow-float backdrop:bg-black/40">
    <form onSubmit={submit} className="flex flex-col gap-3">
      <h2 id="move-title" className="text-base font-semibold">Move {countWords(keys.length, "item")}</h2>
      <fieldset>
        <legend className="sr-only">Destination</legend>
        {others.length > 0 && choice("existing", "An existing feature")}
        {choice("new", "A new feature")}
        {from && choice("unsorted", "Back to Unsorted")}
      </fieldset>
      {destination === "existing" && <label className="flex flex-col gap-1 text-sm font-medium">Feature
        <select className={fieldClass} value={chosen} onChange={event => setTarget(event.target.value)}>
          <option value="">Choose a feature</option>
          <FeatureOptions board={board} exclude={from} />
        </select>
      </label>}
      {destination === "new" && <label className="flex flex-col gap-1 text-sm font-medium">Feature name
        <input ref={nameInput} className={fieldClass} value={name} maxLength={MAX_NAME}
          aria-invalid={Boolean(error)} aria-describedby={error ? "move-error" : undefined}
          onChange={event => setName(event.target.value)} />
      </label>}
      {error && <p id="move-error" role="alert" className="text-sm text-fail">{error}</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className={buttonClass} disabled={busy} onClick={() => onClose()}>Cancel</button>
        <button ref={moveButton} type="submit" className={primaryClass} disabled={saving || !ready}>{busy ? "Saving…" : "Move"}</button>
      </div>
    </form>
  </dialog>;
}
