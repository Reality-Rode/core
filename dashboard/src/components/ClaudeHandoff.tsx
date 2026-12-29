import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { claudeCommand, pastedAnswer, type ClaudeRequest } from "@/lib/claudeHandoff";
import { providerError } from "@/lib/modelSelection";

type Reply = { ok: boolean; error?: string; handoff?: ClaudeRequest; waiting?: boolean };
type Props = {
  task: ClaudeRequest;
  command: string | null;
  check: (answer?: string) => Promise<boolean>;
  cancel: () => void;
};
const primary = "rr-focus rounded-control bg-accent px-3 py-2 text-xs font-semibold text-white disabled:opacity-50";
const secondary = "rr-focus rounded-control border border-border px-3 py-2 text-xs font-medium disabled:opacity-50";

function ClaudeHandoff({ task, command, check, cancel }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [answer, setAnswer] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [manual, setManual] = useState(!command);
  const [sending, setSending] = useState(false);
  const active = useRef(false);

  async function copy(value: string, message: string) {
    try {
      await navigator.clipboard.writeText(value);
      setNotice(message);
    } catch {
      setNotice("Select the text and copy it manually.");
    }
  }

  async function receive(text?: string) {
    if (active.current) return;
    active.current = true;
    setSending(true);
    try {
      if (await check(text && pastedAnswer(text))) setError("");
    } catch (reason) {
      const code = reason instanceof Error ? reason.message : "";
      if (code === "REFUSE_CLAUDE_RESULT") setManual(true);
      if (code !== "REFUSE_BACKEND_BUSY" || text) {
        setError(providerError(code) ?? "Could not check the result. Your draft is still here.");
      }
    } finally {
      active.current = false;
      setSending(false);
    }
  }

  useEffect(() => {
    const window = dialog.current!;
    window.showModal();
    const timer = command ? setInterval(() => { if (!document.hidden) void receive(); }, 3000) : undefined;
    const focus = () => { if (command && !document.hidden) void receive(); };
    document.addEventListener("visibilitychange", focus);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", focus);
      window.close();
    };
  }, [command]);

  return <dialog ref={dialog} aria-labelledby="claude-title" onCancel={event => { event.preventDefault(); cancel(); }}
    className="m-auto max-h-[90dvh] w-[min(36rem,95vw)] overflow-auto rounded-xl border border-border bg-surface p-5 text-sm text-fg shadow-xl backdrop:bg-black/40">
    <h2 id="claude-title" className="text-lg font-semibold">Continue in Claude Code</h2>
    <p className="mt-1 text-xs text-secondary">Selected model · {task.model} · This request expires after 10 minutes.</p>
    <div className="mt-4 space-y-4">
      {command && <>
        <p>Run this command in {task.shell === "powershell" ? "PowerShell" : "your terminal"} on this computer.
          Approve the two Studio tools in Claude Code to read the request and return a suggestion here for review.</p>
        <p className="text-xs text-secondary">Claude Code may save a transcript. Your organization’s managed hooks can still run. Preview the request below before sharing.</p>
        <pre tabIndex={0} className="select-all whitespace-pre-wrap break-all rounded-control border border-border bg-page p-3 text-xs">{command}</pre>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={primary} onClick={() => void copy(command, "Command copied. Run it in your terminal.")}>Copy command</button>
          <span className="text-xs text-secondary">Waiting for Claude Code…</span>
        </div>
      </>}
      <details open={manual} onToggle={event => setManual(event.currentTarget.open)}>
        <summary className="rr-focus cursor-pointer font-semibold">{command ? "Preview request or paste a reply" : "Copy the request into Claude Code"}</summary>
        <p className="mt-2 text-xs text-secondary">Start <code>claude --model {task.model}</code>, paste this request and copy its JSON reply here. Studio can’t verify which model wrote a pasted reply.</p>
        <textarea className="mt-2 w-full rounded-control border border-border bg-page p-2 text-xs" rows={6}
          readOnly aria-label="Prepared request" value={task.prompt} />
        <button type="button" className={secondary} onClick={() => void copy(task.prompt, "Request copied.")}>Copy request</button>
        <label className="mt-3 block text-xs font-semibold">Claude’s JSON reply
          <textarea className="mt-1 block w-full rounded-control border border-border bg-page p-2 font-mono text-xs font-normal"
            rows={5} value={answer} onChange={event => setAnswer(event.target.value)} maxLength={131100} />
        </label>
        <button type="button" className={primary} disabled={sending || !answer.trim()}
          onClick={() => void receive(answer)}>Validate reply</button>
      </details>
      {notice && <p role="status" className="text-xs text-secondary">{notice}</p>}
      {error && <p role="alert" className="text-xs text-warn">{error}</p>}
      <div className="flex items-center justify-between gap-3 border-t border-border pt-3">
        <p className="text-xs text-secondary">Cancel to close the connection and keep your draft.</p>
        <button className={secondary} type="button" onClick={cancel}>Cancel</button>
      </div>
    </div>
  </dialog>;
}

// Each caller retains its own abort signal and original immutable input, including
// project setup and Shadowing dialogs. The browser stores no prompt or reply.
export async function requestClaude<T>(org: string, token: string, action: string, payload: object, signal: AbortSignal): Promise<T> {
  const url = "/api/orgs/" + org + "/author/";
  const headers = { Authorization: "Bearer " + token, "Content-Type": "application/json" };
  const input = JSON.stringify(payload);
  const local = new AbortController();
  const post = async (body: string) => {
    const response = await fetch(url + action, {
      method: "POST", headers, body, signal: AbortSignal.any([signal, local.signal, AbortSignal.timeout(30000)]),
    });
    const result = await response.json() as Reply;
    if (!response.ok || result.ok !== true) throw new Error(result.error || "REFUSE_REQUEST");
    return result;
  };
  const task = (await post(input)).handoff;
  if (!task) throw new Error("REFUSE_HANDOFF_EXPIRED");
  const command = claudeCommand(task);
  const mount = document.createElement("div");
  document.body.append(mount);
  const root = createRoot(mount);
  let completed = false;
  let rejectRequest: (error: Error) => void;
  const cancel = () => rejectRequest(new Error("REFUSE_CLAUDE_CANCELLED"));
  const expiry = setTimeout(() => rejectRequest(new Error("REFUSE_HANDOFF_EXPIRED")), 600000);
  try {
    return await new Promise<T>((resolve, reject) => {
      rejectRequest = reject;
      signal.throwIfAborted();
      signal.addEventListener("abort", cancel, { once: true });
      const check = async (answer?: string) => {
        try {
          const response = await post(JSON.stringify({ ...JSON.parse(input), handoff: task.id, answer }));
          if (response.waiting) return false;
          completed = true;
          resolve(response as T);
          return true;
        } catch (reason) {
          if (reason instanceof Error && ["REFUSE_HANDOFF_EXPIRED", "REFUSE_MODEL_CHANGED"].includes(reason.message)) reject(reason);
          throw reason;
        }
      };
      root.render(<ClaudeHandoff task={task} command={command} cancel={cancel} check={check} />);
    });
  } finally {
    signal.removeEventListener("abort", cancel);
    clearTimeout(expiry);
    local.abort();
    root.unmount();
    mount.remove();
    if (!completed) {
      // The server queues revocation even if another provider owns the worker.
      // Do not claim success if the browser loses contact before acknowledgement.
      const revoked = await fetch(url + "provider/claude/cancel", {
        method: "POST", headers, body: JSON.stringify({ handoff: task.id }),
        keepalive: true, signal: AbortSignal.timeout(10000),
      }).then(response => response.ok).catch(() => false);
      if (!revoked) throw new Error("REFUSE_CLAUDE_CANCEL_PENDING");
    }
  }
}
