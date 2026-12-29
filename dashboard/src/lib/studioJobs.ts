type Command = "draft" | "refine" | "shadow/scenarios" | "project/plan";
type Ticket = { id: string; digest: string };
const memory = new Map<string, Ticket>();

// Possession of the public loopback page is not proof of owning a Google
// sign-in. Keep the tab binding across reloads, separate from job payloads.
let transientSession = "";
export function geminiSession(start = false): Record<string, string> {
  const key = "studio-google-tab";
  let session = transientSession;
  try { session ||= sessionStorage.getItem(key) ?? ""; } catch { /* Memory only. */ }
  if (!session && start) {
    session = crypto.randomUUID();
    transientSession = session;
    try { sessionStorage.setItem(key, session); } catch { /* Memory only. */ }
  }
  return session ? { "X-Studio-Session": session } : {};
}

function storageKey(org: string, command: Command) {
  const params = new URLSearchParams(window.location.search);
  return JSON.stringify(["studio-job", org, params.get("group"), params.get("example") ?? params.get("team"), command]);
}

function read(key: string): Ticket | undefined {
  try {
    const ticket = JSON.parse(sessionStorage.getItem(key) ?? "null");
    if (typeof ticket?.id === "string" && typeof ticket.digest === "string") return ticket;
  } catch { /* Session storage can be disabled. */ }
  return memory.get(key);
}

function save(key: string, ticket?: Ticket) {
  if (ticket) memory.set(key, ticket);
  else memory.delete(key);
  try {
    if (ticket) sessionStorage.setItem(key, JSON.stringify(ticket));
    else sessionStorage.removeItem(key);
  } catch { /* Keep the in-memory ticket for this page. */ }
}

export function pendingDraft(org: string) {
  return Boolean(read(storageKey(org, "draft")));
}

function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal.throwIfAborted();
    const abort = () => { clearTimeout(timer); reject(signal.reason); };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, ms);
    signal.addEventListener("abort", abort, { once: true });
  });
}

// Bind the ticket to the exact input without saving the prompt or any output.
// Only a draft can be retrieved without its input. Never resume a write like stage.
export async function generation<T>(
  org: string, token: string, command: Command, payload: object | undefined, signal: AbortSignal,
): Promise<T> {
  if (payload && "provider" in payload && payload.provider === "claude-code") {
    // Interactive, in-memory handoffs have no persisted job or automatic retry.
    const { requestClaude } = await import("../components/ClaudeHandoff");
    return requestClaude<T>(org, token, command, payload, signal);
  }
  const scope = storageKey(org, command);
  const body = JSON.stringify(payload);
  const digest = body && Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(body))))
    .map(byte => byte.toString(16).padStart(2, "0")).join("");
  signal.throwIfAborted();
  // Keep an interrupted interview or refinement recoverable even if the
  // user tries a different example while the first job is still running.
  const scopedDraft = command === "draft" ? read(scope) : undefined;
  const key = scope + (digest ?? scopedDraft?.digest);
  const previous = read(key) ?? (scopedDraft?.digest === (digest ?? scopedDraft?.digest) ? scopedDraft : undefined);
  if (!body && (command !== "draft" || !previous)) throw new Error("REFUSE_JOB_EXPIRED");
  let submitting = Boolean(body && previous?.digest !== digest);
  const id = submitting ? crypto.randomUUID() : previous!.id;
  if (submitting) {
    const ticket = { id, digest };
    if (command === "draft" && !scopedDraft) save(scope, ticket);
    else save(key, ticket);
  }
  const url = `/api/orgs/${org}/author/`;
  let failures = 0;
  let missing = 0;
  let accepted = false;
  let delay = 500;
  // If the acknowledgement was lost, look up the same ticket. Even a
  // disconnected browser must never repeat a generation to check its status.
  for (;;) {
    signal.throwIfAborted();
    let response: Response;
    let result: { ok: boolean; error?: string; pending?: boolean };
    try {
      response = await fetch(url + (submitting ? command : "jobs/status"), {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`, "Content-Type": "application/json",
          ...geminiSession(),
          ...(submitting ? { "X-Studio-Job": id } : {}),
        },
        body: submitting ? body : JSON.stringify({ id, command }),
        signal: AbortSignal.any([signal, AbortSignal.timeout(15_000)]),
      });
      result = await response.json();
      if (!result || typeof result.ok !== "boolean") throw new Error();
      if (!submitting && response.status === 503 && result.error === "Organization registry unavailable") throw new Error();
    } catch {
      signal.throwIfAborted();
      submitting = false;
      if (++failures > 4) throw new Error("REFUSE_JOB_OFFLINE");
      await pause(1000 * failures, signal);
      continue;
    }
    signal.throwIfAborted();
    submitting = false;
    failures = 0;
    // A reload can race the organization check on the original submission.
    if (!accepted && result.error === "REFUSE_JOB_EXPIRED" && missing++ < 2) {
      await pause(1000, signal);
      continue;
    }
    if (response.status !== 202 || !result.pending) {
      if (read(key)?.id === id) save(key);
      if (command === "draft" && read(scope)?.id === id) save(scope);
      if (!response.ok || !result.ok) throw new Error(result.error || "REFUSE_BACKEND");
      return result as T;
    }
    accepted = true;
    await pause(delay, signal);
    delay = Math.min(delay * 2, 3000);
  }
}
