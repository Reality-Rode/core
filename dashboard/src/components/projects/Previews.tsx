import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { AppWindow, ImageIcon, Play } from "@/components/icons";
import { isAuthoringAvailable } from "@/lib/api";
import { cn } from "@/lib/cn";
import { timeLabel } from "@/lib/displayNames";
import { agoWords, type BoardFeature } from "@/lib/projectBoard";
import {
  cardLabel, chosenVersion, excludedWords, excludingFolder, folderName, LATEST_LIMIT, notStoredWords, oldestFirst, previewTitle, previewUrl, previousVersion,
  SAMPLE_WORDS, sizeWords, splitPreviews, versionWords, type Preview, type PreviewKind, type Previews, type PreviewVersion, type ShowcaseChange,
} from "@/lib/showcase";
import { studioRequest } from "@/lib/studioRequest";
import { Sample, useSample } from "./Sample";
import { buttonClass, fieldClass, primaryClass } from "./shared";

const wrapButton = `${buttonClass} max-w-full text-left [overflow-wrap:anywhere]`;

// The box keeps its size whether or not the picture arrives.
function Thumb({ src, kind, alt, className }: { src: string | null; kind: PreviewKind; alt: string; className: string }) {
  const [failed, setFailed] = useState<string | null>(null);
  const Icon = kind === "video" ? Play : kind === "sample" ? AppWindow : ImageIcon;
  const shown = src && failed !== src;
  return <span className={cn("relative grid shrink-0 place-items-center overflow-hidden bg-page text-muted", className)}>
    {shown && <img src={src} alt={alt} loading="lazy" decoding="async" onError={() => setFailed(src)}
      className="absolute inset-0 size-full object-contain" />}
    {(!shown || kind === "video") && <span className="relative grid size-9 place-items-center rounded-full border border-border bg-surface text-fg">
      <Icon size={18} aria-hidden="true" />
    </span>}
  </span>;
}

export function Cover({ organization, cover }: { organization: string; cover: BoardFeature["cover"] }) {
  // Other copies have no access to saved pictures.
  if (!cover || !isAuthoringAvailable()) return null;
  return <Thumb src={previewUrl(organization, cover.sha, true)} kind={cover.kind} alt=""
    className="size-16 rounded-control border border-border" />;
}

function Card({ organization, preview, now, onOpen }: { organization: string; preview: Preview; now: number; onOpen: () => void }) {
  const version = preview.versions[0];
  const missing = notStoredWords(version);
  const versions = versionWords(preview.versions, version.sha);
  return <li className="min-w-0">
    <button type="button" aria-haspopup="dialog" aria-label={cardLabel(preview, now)} onClick={onOpen}
      className="rr-focus flex h-full w-full flex-col overflow-hidden rounded-control border border-border bg-surface text-left hover:border-border-strong">
      <Thumb src={isAuthoringAvailable() && version.stored && version.thumb ? previewUrl(organization, version.sha, true) : null}
        kind={preview.kind} alt={previewTitle(preview)} className="aspect-video w-full border-b border-border" />
      <span className="flex min-w-0 flex-col gap-1 p-3">
        <span className="line-clamp-3 text-sm font-medium [overflow-wrap:anywhere]">{previewTitle(preview)}</span>
        {preview.kind === "sample" && <span className="text-xs text-secondary">{SAMPLE_WORDS}</span>}
        <span className="text-xs text-secondary">{agoWords(version.at, now)}{preview.pinned && " · Pinned"}</span>
        {versions && <span className="text-xs text-muted">{versions}</span>}
        {missing && <span className="text-xs text-secondary">{missing}</span>}
      </span>
    </button>
  </li>;
}

function Media({ organization, preview, version }: { organization: string; preview: Preview; version: PreviewVersion }) {
  const [failed, setFailed] = useState(false);
  const note = notStoredWords(version)
    ?? (!isAuthoringAvailable() ? "Open the dashboard on your computer to see this."
      : failed ? preview.kind === "video" ? "This video could not be played here." : "The saved copy could not be opened." : null);
  if (note) return <p className="grid min-h-40 place-items-center rounded-control border border-border bg-page p-4 text-center text-sm text-secondary">{note}</p>;
  const shared = {
    src: previewUrl(organization, version.sha), onError: () => setFailed(true),
    width: version.width ?? undefined, height: version.height ?? undefined,
    className: "mx-auto h-auto max-h-[60dvh] w-auto max-w-full rounded-control border border-border bg-page object-contain",
  };
  return preview.kind === "video"
    ? <video {...shared} controls preload="none" playsInline aria-label={previewTitle(preview)}
      className={cn(shared.className, !version.width && "aspect-video w-full")} />
    : <img {...shared} alt={previewTitle(preview)} />;
}

function Figure({ organization, preview, version, now, children }: {
  organization: string; preview: Preview; version: PreviewVersion; now: number; children?: ReactNode;
}) {
  const versions = versionWords(preview.versions, version.sha);
  return <figure className="min-w-0">
    {children || <Media key={version.sha} organization={organization} preview={preview} version={version} />}
    <figcaption className="mt-1 text-xs text-secondary">
      {versions && `${versions}, `}<span title={timeLabel(version.at)}>{agoWords(version.at, now)}</span>
    </figcaption>
  </figure>;
}

function PreviewDialog({ organization, preview, excludedFolders, now, onChanged, onClose }: {
  organization: string;
  preview: Preview;
  excludedFolders: string[];
  now: number;
  onChanged: () => void;
  onClose: (removed?: boolean) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const removeButton = useRef<HTMLButtonElement>(null);
  const keepButton = useRef<HTMLButtonElement>(null);
  // A newer version arriving does not replace the one being looked at.
  const [sha, setSha] = useState(preview.versions[0].sha);
  const [comparing, setComparing] = useState(false);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  // The latest saved list, until the page has read it again.
  const [savedFolders, setSavedFolders] = useState<string[] | null>(null);
  const version = chosenVersion(preview.versions, sha);
  const previous = previousVersion(preview.versions, version.sha);
  const isSample = preview.kind === "sample";
  const sample = useSample(organization, preview, version);
  const folder = folderName(preview.name);
  const excluded = excludingFolder(folder, savedFolders ?? excludedFolders);

  // Focus goes back first, so that after a removal the heading can take it.
  useLayoutEffect(() => {
    const element = dialog.current;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    element?.showModal();
    return () => {
      element?.close();
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  async function run(name: string, change: ShowcaseChange, after?: (reply: { excluded_folders?: string[] }) => void) {
    const control = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setBusy(name);
    setError("");
    try {
      const reply = await studioRequest<{ excluded_folders?: string[] }>(organization, "showcase", change);
      onChanged();
      after?.(reply);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The change was not saved.");
    } finally {
      setBusy("");
      // A disabled button drops focus, so give it back if the button is still there.
      setTimeout(() => {
        const active = document.activeElement;
        if (control?.isConnected && (active === document.body || active === dialog.current)) control.focus();
      });
    }
  }

  function ask(value: boolean) {
    setAsking(value);
    setTimeout(() => (value ? keepButton : removeButton).current?.focus());
  }

  return <dialog ref={dialog} aria-labelledby="preview-title"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}
    onClose={() => { if (!dialog.current?.open) onClose(); }}
    className="m-auto max-h-[calc(100dvh-2rem)] w-[min(60rem,calc(100vw-2rem))] overflow-y-auto rounded-control border border-border bg-surface p-4 text-fg shadow-float backdrop:bg-black/40">
    <div className="flex flex-col gap-4">
      <div className={cn("flex items-start justify-between gap-3", isSample && "sticky -top-4 z-10 -mx-4 -mt-4 border-b border-border bg-surface px-4 py-3")}>
        <h2 id="preview-title" className={cn("min-w-0 text-base font-semibold [overflow-wrap:anywhere]", sample.active && "line-clamp-3")}>{previewTitle(preview)}</h2>
        <div className="flex shrink-0 gap-2">
          {sample.active && <button ref={sample.stopButton} type="button" className={primaryClass} onClick={() => sample.stop()}>Stop</button>}
          <button type="button" className={buttonClass} disabled={Boolean(busy)} onClick={() => onClose()}>Close</button>
        </div>
      </div>
      {comparing && previous
        ? <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2">
          <Figure organization={organization} preview={preview} version={previous} now={now} />
          <Figure organization={organization} preview={preview} version={version} now={now} />
        </div>
        : <Figure organization={organization} preview={preview} version={version} now={now}>
          {isSample && <Sample preview={preview} version={version} sample={sample} disabled={Boolean(busy)} />}
        </Figure>}
      {preview.versions.length > 1 && <div className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-0 max-w-xs flex-1 basis-48 flex-col gap-1 text-sm font-medium">Version
          <select className={fieldClass} value={version.sha} onChange={event => setSha(event.target.value)}>
            {oldestFirst(preview.versions).reverse().map(item => <option key={item.sha} value={item.sha}>
              {versionWords(preview.versions, item.sha)}, {agoWords(item.at, now)}{item.stored ? "" : " (no saved copy)"}
            </option>)}
          </select>
        </label>
        {!isSample && <button type="button" className={buttonClass} disabled={!previous} onClick={() => setComparing(value => !value)}>
          {comparing && previous ? "Show one version" : "Compare with previous version"}</button>}
      </div>}
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted">File</dt><dd className="[overflow-wrap:anywhere]">{preview.name}</dd>
        <dt className="text-muted">Size</dt><dd>{sizeWords(version.size)}{version.width && version.height ? `, ${version.width} × ${version.height}` : ""}</dd>
        {preview.session_title && <><dt className="text-muted">Session</dt><dd className="break-words">{preview.session_title}</dd></>}
      </dl>
      {preview.source === "auto" && Boolean(preview.more) && <p className="text-sm text-secondary">
        {preview.more === 1 ? "1 more file from this session was" : `${preview.more} more files from this session were`} not picked up.</p>}
      {isAuthoringAvailable() && <div className="flex flex-col gap-2">
        {asking ? <div role="group" aria-label="Remove" className="flex flex-col gap-2">
          <p className="text-sm">Remove this from the dashboard with all its saved versions? The file in the project stays.</p>
          <div className="flex flex-wrap gap-2">
            <button ref={keepButton} type="button" className={buttonClass} disabled={Boolean(busy)} onClick={() => ask(false)}>Keep it</button>
            <button type="button" className={primaryClass} disabled={Boolean(busy)}
              onClick={() => {
                if (isSample) sample.stop();
                void run("remove", { action: "remove", id: preview.id }, () => {
                  if (isSample) sample.removed();
                  onClose(true);
                });
              }}>
              {busy === "remove" ? "Removing…" : "Remove"}</button>
          </div>
        </div> : <div className="flex flex-wrap gap-2">
          <button type="button" className={buttonClass} disabled={Boolean(busy)}
            onClick={() => void run("pin", { action: "pin", id: preview.id, pinned: !preview.pinned })}>
            {busy === "pin" ? "Saving…" : preview.pinned ? "Unpin" : "Pin"}</button>
          <button ref={removeButton} type="button" className={buttonClass} disabled={Boolean(busy)} onClick={() => ask(true)}>Remove</button>
          {preview.source === "auto" && folder && <button type="button" className={wrapButton} disabled={Boolean(busy)}
            onClick={() => void run("exclude", { action: "exclude", folder: excluded ?? folder, excluded: !excluded },
              reply => setSavedFolders(reply.excluded_folders ?? null))}>
            {busy === "exclude" ? "Saving…" : excluded ? `Pick up files from ${excluded} again` : `Stop picking up files from ${folder}`}</button>}
        </div>}
        <p role="status" className="text-sm text-secondary">
          {savedFolders && excludedWords(Boolean(excluded))}
        </p>
        {error && <p role="alert" className="text-sm text-fail">{error}</p>}
      </div>}
    </div>
  </dialog>;
}

// Also reachable when none of a folder's files are listed any more.
function ExcludedFolders({ organization, folders, onChanged, onUndone }: {
  organization: string;
  folders: string[];
  onChanged: () => void;
  onUndone: () => void;
}) {
  const [busy, setBusy] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  async function undo(folder: string) {
    setBusy(folder);
    setStatus("");
    setError("");
    try {
      await studioRequest(organization, "showcase", { action: "exclude", folder, excluded: false } satisfies ShowcaseChange);
      setStatus(`${folder}: ${excludedWords(false)}`);
      onUndone();
      onChanged();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The change was not saved.");
    } finally {
      setBusy("");
    }
  }
  return <div className="mt-4 text-sm">
    {folders.length > 0 && <>
      <h3 className="font-medium text-secondary">Folders not picked up</h3>
      <p className="text-xs text-muted">This applies to all projects in this organization.</p>
      <ul className="mt-1 flex flex-col gap-2">
        {folders.map(folder => <li key={folder} className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 [overflow-wrap:anywhere]">{folder}</span>
          <button type="button" className={buttonClass} disabled={Boolean(busy)} aria-label={`Pick up files from ${folder} again`}
            onClick={() => void undo(folder)}>{busy === folder ? "Saving…" : "Pick up again"}</button>
        </li>)}
      </ul>
    </>}
    <p role="status" className="text-secondary [overflow-wrap:anywhere]">{status}</p>
    {error && <p role="alert" className="text-fail">{error}</p>}
  </div>;
}

export function PreviewSection({ organization, previews, now, onChanged }: {
  organization: string;
  previews: Previews;
  now: number;
  onChanged: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const latestList = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState<Preview | null>(null);
  const removedOne = useRef(false);
  const [all, setAll] = useState(false);
  useEffect(() => {
    // The card that opened the dialog goes away with the item.
    if (!open && removedOne.current) heading.current?.focus();
    removedOne.current = false;
  }, [open]);
  const { shared, latest } = splitPreviews(previews.list);
  const shown = all ? latest : latest.slice(0, LATEST_LIMIT);
  const grid = "grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4";
  const cards = (items: Preview[]) => items.map(preview => <Card key={preview.id} organization={organization}
    preview={preview} now={now} onOpen={() => setOpen(preview)} />);
  return <section aria-labelledby="saved-previews" className="min-w-0">
    <h2 id="saved-previews" ref={heading} tabIndex={-1} className="mb-2 scroll-mt-24 text-sm font-semibold outline-none">Images, video and samples</h2>
    {!previews.list.length && <p className="text-sm text-muted">Nothing here yet. Agents can share images, video and samples with the showcase command (docs/showcase.md).</p>}
    {previews.list.length > 0 && !isAuthoringAvailable() && <p className="mb-3 text-sm text-secondary">
      This copy can't show pictures or video, or run samples. Open the dashboard on your computer for that.</p>}
    <div className="flex flex-col gap-4">
      {shared.length > 0 && <div>
        <h3 className="mb-2 text-sm font-medium text-secondary">Shared by agents</h3>
        <ul className={grid}>{cards(shared)}</ul>
      </div>}
      {latest.length > 0 && <div>
        <h3 className="mb-2 text-sm font-medium text-secondary">Latest files</h3>
        <ul ref={latestList} className={grid}>{cards(shown)}</ul>
        {shown.length < latest.length && <button type="button" className={`${buttonClass} mt-3`} onClick={() => {
          setAll(true);
          // Keep keyboard users where the new cards begin once this button is gone.
          setTimeout(() => latestList.current?.querySelectorAll("button")[LATEST_LIMIT]?.focus());
        }}>Show more</button>}
      </div>}
    </div>
    {previews.total > previews.list.length && <p className="mt-2 text-xs text-muted">Showing {previews.list.length} of {previews.total}.</p>}
    {isAuthoringAvailable() && <ExcludedFolders organization={organization} folders={previews.excluded} onChanged={onChanged}
      onUndone={() => heading.current?.focus()} />}
    {open && <PreviewDialog key={open.id} organization={organization} now={now} onChanged={onChanged}
      excludedFolders={previews.excluded} preview={previews.list.find(item => item.id === open.id) ?? open}
      onClose={(removed = false) => {
        removedOne.current = removed;
        setOpen(null);
      }} />}
  </section>;
}
