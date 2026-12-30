import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { FileText, Link2, X } from "lucide-react";
import {
  GUIDE_SOURCE_ACCEPT, MAX_GUIDE_SOURCES,
  guideRequest, guideSourceCount, guideSourceUrl, readGuideSources, validateGuideSources,
  type GuideDocument, type GuideSourceLink,
} from "@/lib/guides";

const control = "rr-focus rounded-control border border-border bg-surface px-2.5 py-1.5 text-xs font-semibold disabled:opacity-50";
const primary = "rr-focus rounded-control bg-accent px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50";
const input = "rr-focus w-full rounded-control border border-border bg-surface px-3 py-2 text-sm text-fg";

export function GuideImport({ organization, teamId, close, generated }: {
  organization: string;
  teamId: string;
  close: () => void;
  generated: (document: GuideDocument) => void;
}) {
  const labelId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const request = useRef<AbortController | null>(null);
  const [paste, setPaste] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [url, setUrl] = useState("");
  const [links, setLinks] = useState<GuideSourceLink[]>();
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState<"discover" | "generate">();
  const [error, setError] = useState("");
  const hasUrl = Boolean(url.trim());
  const pageCount = Number(hasUrl) + selected.length;
  const sourceCount = guideSourceCount(paste, files, pageCount);
  const availableChapters = Math.max(0, MAX_GUIDE_SOURCES - guideSourceCount(paste, files, Number(hasUrl)));
  const sourceError = useMemo(() => validateGuideSources(paste, files, pageCount), [paste, files, pageCount]);
  const canGenerate = sourceCount > 0 && !sourceError;

  useLayoutEffect(() => {
    heading.current?.focus();
    return () => request.current?.abort();
  }, []);

  function cancelRequest() {
    request.current?.abort();
    request.current = null;
    setBusy(undefined);
  }

  async function run(action: "discover" | "generate", task: (signal: AbortSignal) => Promise<void>) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(action);
    setError("");
    try {
      await task(controller.signal);
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not import material.");
    } finally {
      if (request.current === controller && !controller.signal.aborted) {
        request.current = null;
        setBusy(undefined);
      }
    }
  }

  function discover() {
    void run("discover", async signal => {
      const inputUrl = guideSourceUrl(url);
      const result = await guideRequest(organization, teamId, "discover", { url: inputUrl }, signal);
      signal.throwIfAborted();
      const seen = new Set([inputUrl, result.url]);
      setLinks(result.links.filter(link => {
        if (seen.has(link.url)) return false;
        seen.add(link.url);
        return true;
      }));
      setSelected([]);
    });
  }

  function generate() {
    void run("generate", async signal => {
      const guideId = `guide-${crypto.randomUUID()}`;
      const chapters = links?.filter(link => selected.includes(link.url)).map(link => link.url) ?? [];
      const urls = hasUrl ? [guideSourceUrl(url), ...chapters] : [];
      const sources = await readGuideSources(paste, files, signal, urls.length);
      const result = await guideRequest(organization, teamId, "import", { guide_id: guideId, sources, urls }, signal);
      signal.throwIfAborted();
      if (result.document.guide_id !== guideId || result.document.team_id !== teamId) {
        throw new Error("Studio returned a Guide for a different draft or team.");
      }
      generated(result.document);
    });
  }

  function changeUrl(value: string) {
    setUrl(value);
    setLinks(undefined);
    setSelected([]);
    setError("");
  }

  return <section aria-labelledby={labelId} className="space-y-4 rounded-control border border-border bg-surface p-4 sm:p-5">
    <header className="flex items-start justify-between gap-3 border-b border-border pb-4">
      <div>
        <h2 id={labelId} ref={heading} tabIndex={-1} className="rr-focus text-lg font-semibold">Import material</h2>
        <p className="mt-1 text-sm text-secondary">Turn instructional material into an editable Guide with ordered steps and references.</p>
      </div>
      <button type="button" className={control} aria-label="Close material import" onClick={close}><X size={16} /></button>
    </header>
    <fieldset disabled={Boolean(busy)} className="min-w-0 space-y-4">
      <legend className="sr-only">Source material</legend>
      <section className="space-y-3">
        <h3 className="flex items-center gap-2 text-sm font-semibold"><Link2 size={16} /> Public lesson pages</h3>
        <div className="flex flex-wrap items-end gap-2">
          <label className="min-w-0 flex-1 basis-56 space-y-1 text-xs font-semibold">
            <span>Public HTTPS lesson or course URL</span>
            <input className={input} type="url" value={url} onChange={event => changeUrl(event.target.value)}
              placeholder="https://example.com/course" />
          </label>
          <button type="button" className={control} disabled={!hasUrl || Boolean(busy)} onClick={discover}>Find chapters</button>
          {hasUrl && <button type="button" className={control} onClick={() => changeUrl("")}>Remove URL and chapters</button>}
        </div>
        <p className="text-xs text-secondary">Studio reads the lesson page and selected chapters. Add local captions to include spoken instructions.</p>
        {links && <fieldset className="min-w-0 space-y-2 rounded-control border border-border bg-surface-subtle px-3 py-2">
          <legend className="px-1 text-xs font-semibold">Chapters</legend>
          {links.length > 0 ? <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-secondary">{selected.length} of {links.length} chapters selected.</p>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={control}
                  disabled={!availableChapters || selected.length === Math.min(links.length, availableChapters)}
                  onClick={() => {
                    setSelected(links.slice(0, availableChapters).map(link => link.url));
                    setError("");
                  }}>
                  {links.length > availableChapters && availableChapters > 0 ? `Select first ${availableChapters}` : "Select all chapters"}
                </button>
                <button type="button" className={control} disabled={!selected.length} onClick={() => {
                  setSelected([]);
                  setError("");
                }}>Clear selection</button>
              </div>
            </div>
            <ul className="max-h-64 space-y-2 overflow-y-auto">
              {links.map(link => <li key={link.url}>
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" className="rr-focus mt-1" value={link.url} checked={selected.includes(link.url)}
                    disabled={!selected.includes(link.url) && selected.length >= availableChapters}
                    onChange={event => {
                      const checked = event.currentTarget.checked;
                      setSelected(current => checked ? [...current, link.url] : current.filter(item => item !== link.url));
                      setError("");
                    }} />
                  <span className="min-w-0 break-words">{link.title}<span className="block text-xs text-secondary">{link.url}</span></span>
                </label>
              </li>)}
            </ul>
          </> : <p role="status" className="text-sm text-secondary">No chapter links found. You can generate from the original page.</p>}
        </fieldset>}
      </section>
      <section className="space-y-3 border-t border-border pt-4">
        <h3 className="flex items-center gap-2 text-sm font-semibold"><FileText size={16} /> Text and files</h3>
        <label className="block space-y-1 text-xs font-semibold">
          <span>Paste Markdown or plain text</span>
          <textarea className={input} rows={6} value={paste} onChange={event => { setPaste(event.target.value); setError(""); }} />
        </label>
        <div className="space-y-2 rounded-control border border-border bg-surface-subtle px-3 py-2.5">
          <label className="block space-y-1 text-xs font-semibold">
            <span>Add source files</span>
            <input className="rr-focus block max-w-full text-sm file:mr-2 file:rounded-control file:border file:border-border file:bg-surface file:px-2 file:py-1 file:text-xs file:font-semibold file:text-fg"
              type="file" multiple accept={GUIDE_SOURCE_ACCEPT} onChange={event => {
                const input = event.currentTarget;
                const added = Array.from(input.files ?? []);
                input.value = "";
                if (!added.length) return;
                const next = [...files, ...added];
                const problem = validateGuideSources(paste, next, pageCount);
                setError(problem ?? "");
                if (!problem) setFiles(next);
              }} />
          </label>
          <p className="text-xs text-secondary">Markdown, text, HTML, SRT/VTT captions and PNG, JPEG or WebP stills.</p>
          {files.length > 0 && <ul className="max-h-40 space-y-1 overflow-y-auto">
            {files.map((file, index) => <li key={index} className="flex items-center justify-between gap-2 text-sm">
              <span className="min-w-0 break-words">{file.name}</span>
              <button type="button" className={control} aria-label={`Remove ${file.name}`} onClick={() => {
                setFiles(current => current.filter((_file, position) => position !== index));
                setError("");
              }}><X size={14} /></button>
            </li>)}
          </ul>}
        </div>
      </section>
    </fieldset>
    {(error || sourceError) && <p role="alert" className="break-words text-sm text-fail">{error || sourceError}</p>}
    <footer className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
      <button type="button" className={primary} disabled={Boolean(busy) || !canGenerate} onClick={generate}>Generate draft</button>
      {busy && <>
        <button type="button" className={control} onClick={cancelRequest}>Cancel request</button>
        <p role="status" className="text-xs text-secondary">{busy === "discover" ? "Finding chapters…" : "Generating draft…"}</p>
      </>}
      <p className="text-xs text-secondary">{sourceCount} of {MAX_GUIDE_SOURCES} sources selected ({pageCount} {pageCount === 1 ? "page" : "pages"}, {files.length} {files.length === 1 ? "file" : "files"}{paste.trim() ? ", pasted text" : ""}). Up to 8 MiB total.</p>
    </footer>
  </section>;
}
