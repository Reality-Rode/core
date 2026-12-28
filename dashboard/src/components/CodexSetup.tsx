import { useEffect, useState } from "react";
import { ErrorBanner } from "@/components/shell";

export type WorkflowCandidate = { workflow_id: string; name: string; reason: string };

type StudioEndpoint =
  | "provider/status"
  | "provider/configure"
  | "provider/login/start"
  | "provider/login/poll"
  | "provider/login/cancel"
  | "provider/test"
  | "shadow/scenarios"
  | "workflow/preview"
  | "workflow/demo"
  | "workflow/start";

export class StudioRequestError extends Error {
  constructor(message: string, readonly candidates: WorkflowCandidate[] = []) {
    super(message);
  }
}

export async function studioRequest<T>(
  organization: string,
  endpoint: StudioEndpoint,
  payload?: Record<string, string>,
  signal?: AbortSignal,
): Promise<T> {
  // Use the same document-scoped authorization as the rest of Studio.
  const token = document.querySelector('meta[name="rr-author-token"]')?.getAttribute("content");
  if (!token || !organization) throw new Error("Local Studio authoring is unavailable.");
  const response = await fetch(`/api/orgs/${organization}/author/${endpoint}`, {
    method: payload === undefined ? "GET" : "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
    signal,
  });
  const result = (await response.json().catch(() => null)) as
    | (T & { ok: boolean; error?: string; candidates?: WorkflowCandidate[] })
    | null;
  if (!response.ok || result?.ok !== true) {
    throw new StudioRequestError(
      result?.error || `Studio request failed (HTTP ${response.status}).`,
      result?.candidates,
    );
  }
  return result;
}

type ProbeUsage = {
  status: "available" | "unavailable";
  input_tokens?: number;
  output_tokens?: number;
  cost?: number;
};

type ProviderStatus = {
  model: string;
  login_pending: boolean;
  refusal: string | null;
  states: {
    installed: boolean;
    signed_in: boolean;
    model_available: boolean;
    probe: "unverified" | "failed" | "passed";
    execution_permitted: boolean;
  };
  probe?: { usage?: ProbeUsage };
};

const buttonClass =
  "rounded-control border border-border bg-page px-3 py-1.5 font-medium hover:bg-surface-subtle disabled:opacity-50";

const refusalCopy: Record<string, string> = {
  REFUSE_NOT_INSTALLED: "The approved Codex CLI was unavailable.",
  REFUSE_MODEL: "Save a model ID available to your Codex account.",
  REFUSE_AUTH_POLICY: "Sign in with a supported ChatGPT account.",
  REFUSE_ACCOUNT_CHANGED: "The Codex account changed. Check the connection and run a new probe.",
  REFUSE_TOOL_ISOLATION: "The host could not verify tool isolation.",
  REFUSE_LOGIN_MISSING: "The sign-in session ended. Check the connection or start sign-in again.",
  REFUSE_LOGIN_PENDING: "A sign-in session is already in progress.",
};

function explainRefusal(code: string): string {
  return refusalCopy[code] ? `${refusalCopy[code]} (${code})` : code;
}

function verifiedAuthorizationUrl(value: string): string {
  const url = new URL(value);
  if (
    !["https://auth.openai.com", "https://chatgpt.com"].includes(url.origin) ||
    url.username || url.password
  ) {
    throw new Error("Codex returned an unsupported sign-in address.");
  }
  return url.href;
}

export function CodexSetup({
  organization,
  authoringBusy,
  onExecutionPermitted,
}: {
  organization: string;
  authoringBusy: boolean;
  onExecutionPermitted: (permitted: boolean) => void;
}) {
  const [status, setStatus] = useState<ProviderStatus | null>(null);
  const [model, setModel] = useState("");
  const [authorizationUrl, setAuthorizationUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    onExecutionPermitted(false);
    // The local Studio worker accepts one request at a time. A Strict Mode
    // setup that is immediately cleaned up must not occupy that slot.
    queueMicrotask(() => {
      if (controller.signal.aborted) return;
      void studioRequest<ProviderStatus>(organization, "provider/status", undefined, controller.signal)
        .then((next) => {
          if (controller.signal.aborted) return;
          setStatus(next);
          setModel(next.model);
          onExecutionPermitted(next.states.execution_permitted && !next.login_pending);
        })
        .catch((err: Error) => {
          if (!controller.signal.aborted) setError(explainRefusal(err.message));
        })
        .finally(() => {
          if (!controller.signal.aborted) setBusy(false);
        });
    });
    return () => controller.abort();
  }, [organization, onExecutionPermitted]);

  const updateConnection = async (
    endpoint: Extract<StudioEndpoint, `provider/${string}`>,
  ) => {
    setBusy(true);
    setError(null);
    onExecutionPermitted(false);
    try {
      if (endpoint === "provider/login/start") {
        const login = await studioRequest<{ authorization_url: string }>(organization, endpoint, {});
        setStatus((current) => current && {
          ...current,
          login_pending: true,
          refusal: null,
          probe: undefined,
          states: {
            installed: true,
            signed_in: false,
            model_available: false,
            probe: "unverified",
            execution_permitted: false,
          },
        });
        setAuthorizationUrl(verifiedAuthorizationUrl(login.authorization_url));
      } else {
        const payload: Record<string, string> | undefined = endpoint === "provider/status"
          ? undefined
          : endpoint === "provider/configure" ? { model: model.trim() } : {};
        const next = await studioRequest<ProviderStatus>(organization, endpoint, payload);
        setStatus(next);
        if (endpoint === "provider/configure" || !status) setModel(next.model);
        if (!next.login_pending) setAuthorizationUrl(null);
        onExecutionPermitted(next.states.execution_permitted && !next.login_pending);
      }
    } catch (err) {
      setError(explainRefusal(err instanceof Error ? err.message : String(err)));
    } finally {
      setBusy(false);
    }
  };

  const states = status?.states;
  const statusRows = [
    ["Installed", states?.installed === undefined ? "Unknown" : states.installed ? "Yes" : "Unavailable"],
    ["Signed in", status?.login_pending ? "Pending" : states?.signed_in ? "Yes" : "Unverified"],
    ["Model available", states?.model_available ? "Yes" : "Unverified"],
    ["Live probe", states?.probe ?? "Unverified"],
    ["Execution permitted", !busy && states?.execution_permitted && !error ? "Yes" : "Blocked"],
  ];
  const disabled = busy || authoringBusy;
  const usage = status?.probe?.usage;

  return (
    <section className="mb-4 space-y-3 rounded-control border border-border bg-surface p-4" aria-labelledby="codex-setup">
      <div>
        <h2 id="codex-setup" className="text-sm font-semibold">Local Codex connection</h2>
        <p className="mt-1 text-xs text-muted">Codex App Server runs on this host and uses managed ChatGPT sign-in. Mock is available for offline drafting.</p>
      </div>
      <ErrorBanner message={error} title="Codex connection error" />
      {status?.refusal && <p className="text-xs text-warn" role="status">{explainRefusal(status.refusal)}</p>}
      <dl className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-5" aria-live="polite">
        {statusRows.map(([label, value]) => (
          <div key={label} className="rounded-control border border-border bg-page p-2">
            <dt className="text-muted">{label}</dt>
            <dd className="mt-1 font-medium capitalize text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-wrap items-end gap-2 text-xs">
        <label className="flex flex-col gap-1">
          <span className="font-medium text-secondary">Codex model ID</span>
          <input
            value={model}
            onChange={(event) => setModel(event.target.value)}
            disabled={disabled || status?.login_pending}
            maxLength={128}
            className="rounded-control border border-border bg-page px-2.5 py-1.5 font-mono"
          />
        </label>
        <button type="button" className={buttonClass}
          disabled={disabled || !model.trim() || model.trim() === status?.model || status?.login_pending}
          onClick={() => void updateConnection("provider/configure")}>Save model</button>
        <button type="button" className={buttonClass} disabled={disabled}
          onClick={() => void updateConnection("provider/status")}>Refresh status</button>
        {status?.login_pending ? (
          <>
            {authorizationUrl && (
              <a href={authorizationUrl} target="_blank" rel="noopener noreferrer" className={buttonClass}>
                Open ChatGPT sign-in
              </a>
            )}
            <button type="button" className={buttonClass} disabled={disabled}
              onClick={() => void updateConnection("provider/login/poll")}>Check sign-in</button>
            <button type="button" className={buttonClass} disabled={disabled}
              onClick={() => void updateConnection("provider/login/cancel")}>Cancel sign-in</button>
          </>
        ) : (
          <button type="button" className={buttonClass} disabled={disabled || !states?.installed}
            onClick={() => void updateConnection("provider/login/start")}>
            {states?.signed_in ? "Reconnect Codex" : "Connect Codex"}
          </button>
        )}
        <button type="button" className={buttonClass}
          disabled={disabled || !status?.model || model.trim() !== status.model ||
            !states?.signed_in || !states.model_available || status.login_pending}
          onClick={() => void updateConnection("provider/test")}>Run live probe</button>
      </div>
      {busy && <p role="status" className="text-xs text-muted">Checking the Codex connection…</p>}
      {status?.probe && (
        <p className="text-xs text-muted" role="status">
          {usage?.status === "available"
            ? `Probe usage · ${usage.input_tokens} input tokens · ${usage.output_tokens} output tokens`
            : "Probe usage is unavailable."}
          {typeof usage?.cost === "number" ? ` · Reported cost ${usage.cost}` : ""}
        </p>
      )}
    </section>
  );
}
