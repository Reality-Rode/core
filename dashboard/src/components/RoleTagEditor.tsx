import { useEffect, useId, useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import { roleTagDraft } from "@/lib/api";
import { roleTagOptions } from "@/lib/roleTags";

type Draft = { artifact_markdown: string; tags: string[] };

export function RoleTagEditor({ organization, markdown, available, disabled, onChange, onPending }: {
  organization: string;
  markdown: string;
  available: string[];
  disabled: boolean;
  onChange: (next: string) => void;
  onPending: (pending: boolean) => void;
}) {
  const list = useId();
  const input = useRef<HTMLInputElement>(null);
  const request = useRef<AbortController | null>(null);
  const [draft, setDraft] = useState<Draft>();
  const [original, setOriginal] = useState<Draft>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const current = draft?.artifact_markdown === markdown;
  const tags = current ? draft.tags : [];
  const options = roleTagOptions(available, tags, query);
  const index = Math.min(active, options.length - 1);
  const expanded = open && current && !disabled;

  // The server uses the same YAML parser as promotion. A result only applies
  // to its own source, even if another document opens while it is in flight.
  useEffect(() => {
    if (current) return;
    const controller = new AbortController();
    setOriginal(undefined);
    setError("");
    setQuery("");
    setOpen(false);
    const timer = setTimeout(() => {
      roleTagDraft(organization, markdown, controller.signal).then(result => {
        if (!controller.signal.aborted) setDraft(result);
      }, err => {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Could not read role tags.");
      });
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [organization, markdown, current, retry]);

  useEffect(() => () => {
    request.current?.abort();
    if (request.current) onPending(false);
  }, [markdown, onPending]);

  function apply(result: Draft) {
    setDraft(result);
    setError("");
    setQuery("");
    setOpen(false);
    setActive(0);
    onChange(result.artifact_markdown);
  }

  async function update(next: string[]) {
    if (request.current || disabled || !current) return;
    const controller = new AbortController();
    request.current = controller;
    input.current?.focus();
    setOpen(false);
    onPending(true);
    try {
      const result = await roleTagDraft(organization, markdown, controller.signal, next);
      if (controller.signal.aborted) return;
      setOriginal(original ?? draft);
      apply(result);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "Could not update tags.");
    } finally {
      if (!controller.signal.aborted) {
        request.current = null;
        onPending(false);
      }
    }
  }

  function move(next: number) {
    setActive(next);
    document.getElementById(`${list}-${next}`)?.scrollIntoView({ block: "nearest" });
  }

  return <section className="space-y-2 text-xs" aria-label="Role tags">
    <div className="flex flex-wrap items-center gap-x-4">
      <h3 className="mr-auto font-semibold">Role tags</h3>
      {tags.length > 0 && <button type="button" className="rr-focus min-h-10 font-medium text-accent-mid"
        disabled={disabled} onClick={() => void update([])}>Clear tags</button>}
      {current && original && <button type="button" className="rr-focus min-h-10 font-medium text-accent-mid"
        disabled={disabled} onClick={() => { apply(original); setOriginal(undefined); }}>Cancel tag changes</button>}
    </div>
    <div className="flex flex-wrap items-center gap-2" aria-live="polite">
      {tags.map((tag, i) => <span key={tag} className="inline-flex max-w-full items-center rounded-full bg-accent-tint pl-3 text-accent-mid">
        <span className="break-all font-medium">{tag}</span>
        <button type="button" className="rr-focus grid size-10 shrink-0 place-items-center rounded-full hover:bg-page"
          aria-label={`Remove tag ${tag}`} disabled={disabled} onClick={() => void update(tags.filter((_, j) => j !== i))}>
          <X size={15} aria-hidden />
        </button>
      </span>)}
      {current && !tags.length && <span className="text-secondary">No tags</span>}
      {!current && !error && <span className="text-secondary">Reading tags…</span>}
    </div>
    <div className="relative">
      <input ref={input} role="combobox" aria-label="Find or add a role tag" aria-autocomplete="list"
        aria-expanded={expanded} aria-controls={expanded ? list : undefined}
        aria-activedescendant={expanded && index >= 0 ? `${list}-${index}` : undefined}
        className="rr-focus min-h-11 w-full rounded-control border border-border bg-page pl-3 pr-10 text-sm"
        autoComplete="off" placeholder="Find or add a role tag" value={query}
        disabled={!current} readOnly={disabled}
        onFocus={() => setOpen(true)} onClick={() => setOpen(true)} onBlur={() => setOpen(false)}
        onChange={event => { setQuery(event.target.value); setOpen(true); setActive(0); }}
        onKeyDown={event => {
          if (disabled || event.nativeEvent.isComposing) return;
          if (event.key === "Escape") {
            setOpen(false);
            setQuery("");
            setActive(0);
          } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setOpen(true);
            const step = event.key === "ArrowDown" ? 1 : -1;
            if (options.length) move(!expanded ? (step > 0 ? 0 : options.length - 1)
              : (index + step + options.length) % options.length);
          } else if (event.key === "Enter" && expanded && index >= 0 && (!query || query.trim())) {
            event.preventDefault();
            void update([...tags, options[index].tag]);
          }
        }} />
      <ChevronDown size={16} className="pointer-events-none absolute right-3 top-3.5 text-secondary" aria-hidden />
      {expanded && <ul role="listbox" id={list} aria-label="Role tag suggestions"
        className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-control border border-border bg-surface p-1 shadow-lg">
        {options.map(({ tag, create }, i) => <li role="option" key={tag} id={`${list}-${i}`} aria-selected={i === index}
          className={`flex min-h-11 cursor-pointer items-center break-all rounded-control px-3 text-sm hover:bg-page ${i === index ? "bg-accent-tint text-accent-mid" : ""}`}
          onMouseDown={event => event.preventDefault()} onClick={() => void update([...tags, tag])}>
          {create ? `Add “${tag}”` : tag}
        </li>)}
        {!options.length && <li role="option" aria-disabled="true" className="p-3 text-secondary">
          {query.trim() ? "Tag already added" : "Type a new tag"}
        </li>}
      </ul>}
    </div>
    <p className="text-secondary">Tags help you find this role. They leave routing and knowledge access unchanged.
      In the YAML editor, use <code>studio_tags</code>.</p>
    {error && <p role="alert" className="text-fail">{error} {!current &&
      <button type="button" className="rr-focus underline" onClick={() => setRetry(value => value + 1)}>Retry</button>}</p>}
  </section>;
}
