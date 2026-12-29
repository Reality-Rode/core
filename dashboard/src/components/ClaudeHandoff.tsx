import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Check, ClipboardPaste, Copy, ExternalLink } from "lucide-react";
import { claudeTickets, correctionPrompt, preparedPrompt, submitReply, type ClaudeRequest } from "@/lib/claudeHandoff";
import { modelLabel, providerError } from "@/lib/modelSelection";

type Reply = { ok: boolean; error?: string; handoff?: ClaudeRequest; waiting?: boolean };
type Props = {
  task: ClaudeRequest;
  action: string;
  check: (answer: string) => Promise<void>;
  cancel: () => void;
};
const button = "rr-focus inline-flex items-center justify-center gap-2 rounded-control px-3 py-2 text-sm font-semibold disabled:opacity-50";
const primary = button + " bg-accent text-white";
const secondary = button + " border border-border bg-surface";
const number = "flex size-6 shrink-0 items-center justify-center rounded-full bg-page text-xs font-semibold text-accent-mid ring-1 ring-border";
const field = "rr-focus block w-full rounded-control border border-border bg-page p-3 text-sm font-normal leading-5 text-fg";

function ClaudeHandoff({ task, action, check, cancel }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const prompt = useRef<HTMLTextAreaElement>(null);
  const reply = useRef<HTMLTextAreaElement>(null);
  const preview = useRef<HTMLDetailsElement>(null);
  const [answer, setAnswer] = useState("");
  const [copied, setCopied] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [showCorrection, setShowCorrection] = useState(false);
  const [manualCopy, setManualCopy] = useState(false);
  const model = modelLabel({ provider: "claude-code", model: task.model });
  const review = action === "project/plan" ? "Review team" : action === "shadow/scenarios" ? "See scenarios" : "Review draft";

  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);

  async function copyPrompt() {
    try {
      await navigator.clipboard.writeText(task.prompt);
      setCopied(true);
      setNotice("Prompt copied. Paste it into a new Claude chat.");
    } catch {
      if (!preview.current || !prompt.current) return;
      preview.current.open = true;
      prompt.current.focus();
      prompt.current.select();
      setNotice("The prompt is selected. Choose Copy, then paste it into Claude.");
    }
  }

  function updateAnswer(value: string) {
    setAnswer(value);
    setError("");
    setShowCorrection(false);
    setManualCopy(false);
  }

  async function pasteReply() {
    try {
      const text = await navigator.clipboard.readText();
      if (text.trim() && text.trim() !== task.prompt.trim()) {
        updateAnswer(text);
        return;
      }
    } catch { /* Manual paste also works when clipboard access is unavailable. */ }
    reply.current?.focus();
    setError("Copy Claude’s full reply, then paste it into the box.");
  }

  async function receive() {
    if (sending || !answer.trim()) return;
    setSending(true);
    setError("");
    setShowCorrection(false);
    try {
      await check(answer);
    } catch (reason) {
      const code = reason instanceof Error ? reason.message : "";
      setShowCorrection(code === "REFUSE_CLAUDE_RESULT");
      setError(providerError(code) ?? "We couldn’t check that reply. Your text is still here. Try again.");
      setSending(false);
    }
  }

  async function copyCorrection() {
    try {
      await navigator.clipboard.writeText(correctionPrompt);
      setError("Message copied. Paste it in the same Claude chat, then bring the new reply back here.");
    } catch {
      setManualCopy(true);
    }
  }

  return <dialog ref={dialog} aria-labelledby="claude-title" onCancel={event => { event.preventDefault(); cancel(); }}
    className="m-auto w-[min(34rem,95vw)] max-h-[92dvh] overflow-auto rounded-xl border border-border bg-surface text-sm text-fg shadow-xl backdrop:bg-black/40">
    <div className="space-y-5 p-5">
      <header>
        <h2 id="claude-title" className="text-lg font-semibold">Ask Claude</h2>
        <p className="mt-1 text-sm text-secondary">Use your own Claude chat. Nothing is sent to Claude automatically.</p>
      </header>
      <div className="flex gap-3">
        <span aria-hidden="true" className={number}>1</span>
        <div className="min-w-0 flex-1 space-y-2">
          <h3 className="font-semibold leading-6">Copy your prompt</h3>
          <p className="text-secondary">Preview the prompt to check for private details before you share it with Claude.</p>
          <button type="button" className={copied ? secondary : primary} onClick={() => void copyPrompt()}>
            {copied ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
            {copied ? "Copied" : "Copy prompt"}
          </button>
          <details ref={preview}>
            <summary className="rr-focus cursor-pointer text-xs font-semibold text-accent-mid">Preview prompt</summary>
            <textarea ref={prompt} className={field + " mt-2"} rows={6} readOnly aria-label="Prompt for Claude" value={task.prompt} />
          </details>
          {notice && <p role="status" className="text-xs text-secondary">{notice}</p>}
        </div>
      </div>
      <div className="flex gap-3">
        <span aria-hidden="true" className={number}>2</span>
        <div className="min-w-0 flex-1 space-y-2">
          <h3 className="font-semibold leading-6">Paste it into Claude and send</h3>
          <p className="text-secondary">Start a new chat, choose {model} if available, then send the prompt. Copy Claude’s entire reply.</p>
          <a className={secondary} target="_blank" rel="noopener noreferrer" href="https://claude.ai/">
            Open Claude <ExternalLink size={14} aria-hidden="true" />
          </a>
        </div>
      </div>
      <div className="flex gap-3">
        <span aria-hidden="true" className={number}>3</span>
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="claude-answer" className="font-semibold leading-6">Paste Claude’s reply here</label>
            {typeof navigator.clipboard?.readText === "function" && <button type="button" disabled={sending}
              className="rr-focus inline-flex items-center gap-1 text-xs font-semibold text-accent-mid" onClick={() => void pasteReply()}>
              <ClipboardPaste size={14} aria-hidden="true" /> Paste reply
            </button>}
          </div>
          <textarea id="claude-answer" ref={reply} className={field} rows={4} spellCheck={false} autoComplete="off"
            placeholder="Paste the full reply, even if it looks like code." value={answer}
            readOnly={sending} onChange={event => updateAnswer(event.target.value)} />
          {error && <p role="alert" className="text-sm text-warn">{error}</p>}
          {showCorrection && <button className={secondary} type="button" onClick={() => void copyCorrection()}>
            <Copy size={14} aria-hidden="true" /> Copy a message asking Claude to fix it
          </button>}
          {manualCopy && <textarea className={field} readOnly rows={4} aria-label="Message to copy into Claude" value={correctionPrompt} />}
        </div>
      </div>
    </div>
    <footer className="sticky bottom-0 flex items-center justify-between gap-3 border-t border-border bg-surface px-5 py-3">
      <button className={secondary} type="button" onClick={cancel}>Cancel</button>
      <button className={primary} type="button" disabled={sending || !answer.trim()} onClick={() => void receive()}>
        {sending ? "Checking reply…" : review}
      </button>
    </footer>
  </dialog>;
}

// Each caller retains its original input. Neither the prompt nor the reply is
// persisted in the browser or included in the link to Claude.
export async function requestClaude<T>(org: string, token: string, action: string, payload: object, signal: AbortSignal): Promise<T> {
  const url = "/api/orgs/" + org + "/author/";
  const headers = { Authorization: "Bearer " + token, "Content-Type": "application/json" };
  const input = JSON.stringify(payload);
  const local = new AbortController();
  const post = async (body: string, preparing = false) => {
    const response = await fetch(url + action, {
      method: "POST", headers, body,
      signal: preparing ? AbortSignal.timeout(30000) : AbortSignal.any([signal, local.signal, AbortSignal.timeout(30000)]),
    });
    const result = await response.json() as Reply;
    if (!response.ok || result.ok !== true) throw new Error(result.error || "REFUSE_REQUEST");
    return result;
  };
  const release = async (handoff: string) => fetch(url + "provider/claude/cancel", {
    method: "POST", headers, body: JSON.stringify({ handoff }),
    keepalive: true, signal: AbortSignal.timeout(10000),
  }).then(response => response.ok).catch(() => false);
  const tickets = claudeTickets(
    async () => preparedPrompt((await post(input, true)).handoff, "model" in payload && payload.model),
    release,
  );
  signal.throwIfAborted();
  const task = await tickets.issue();
  const mount = document.createElement("div");
  document.body.append(mount);
  const root = createRoot(mount);
  let completed = false;
  let rejectRequest: (error: Error) => void;
  const cancel = () => rejectRequest(new Error("REFUSE_CLAUDE_CANCELLED"));
  try {
    return await new Promise<T>((resolve, reject) => {
      rejectRequest = reject;
      signal.throwIfAborted();
      signal.addEventListener("abort", cancel, { once: true });
      const check = async (answer: string) => {
        const result = await submitReply(task, answer, async (handoff, reply) => {
          const response = await post(JSON.stringify({ ...JSON.parse(input), handoff, answer: reply }));
          if (response.waiting || response.handoff) throw new Error("REFUSE_CLAUDE_RESULT");
          return response;
        }, async () => {
          const next = await tickets.issue();
          if (next.prompt !== task.prompt) await release(next.id);
          return next;
        });
        completed = true;
        resolve(result as T);
      };
      root.render(<ClaudeHandoff task={task} action={action} cancel={cancel} check={check} />);
    });
  } finally {
    signal.removeEventListener("abort", cancel);
    local.abort();
    root.unmount();
    mount.remove();
    if (!completed && !await tickets.cancel()) throw new Error("REFUSE_CLAUDE_CANCEL_PENDING");
  }
}
