import { generation } from "@/lib/studioJobs";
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
  | "workflow/start"
  | "workflow/documents"
  | "project/instructions"
  | "project/plan"
  | "project/folder"
  | "create-guided-project";

export class StudioRequestError extends Error {
  constructor(message: string, readonly candidates: WorkflowCandidate[] = []) {
    super(message);
  }
}

export async function studioRequest<T>(
  organization: string,
  endpoint: StudioEndpoint,
  payload?: object,
  signal?: AbortSignal,
): Promise<T> {
  // Use the same document-scoped authorization as the rest of Studio.
  const token = document.querySelector('meta[name="rr-author-token"]')?.getAttribute("content");
  if (!token || !organization) throw new Error("Local Studio authoring is unavailable.");
  if (endpoint === "shadow/scenarios" || endpoint === "project/plan") {
    return generation<T>(organization, token, endpoint, payload, signal ?? new AbortController().signal);
  }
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
  available_models: string[];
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
  REFUSE_MODEL: "Choose a model available to your Codex account.",
  REFUSE_SIGNED_OUT: "Connect a ChatGPT account to list available models.",
  REFUSE_AUTH_POLICY: "Sign in with a supported ChatGPT account.",
  REFUSE_ACCOUNT_CHANGED: "The Codex account changed. Check the connection and run a new probe.",
  REFUSE_TOOL_ISOLATION: "The host could not verify tool isolation.",
  REFUSE_LOGIN_MISSING: "The sign-in session ended. Check the connection or start sign-in again.",
  REFUSE_LOGIN_PENDING: "A sign-in session is already in progress.",
  REFUSE_BACKEND_BUSY: "Studio is still working. Refresh status when the current request finishes.",
  REFUSE_PROVIDER: "Codex provider readiness changed. Refresh the connection status and run a new probe if needed.",
  REFUSE_RESULT: "Codex did not return a valid response. Review the request and try again when ready.",
};

function explainRefusal(code: string): string {
  return refusalCopy[code] ?? "The Codex connection check failed. Refresh status and check the connection before trying again.";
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

export function useCodexSetup(organization: string, enabled: boolean) {
  const [status, setStatus] = useState<ProviderStatus | null>(null);
  const [model, setModel] = useState("");
  const [authorizationUrl, setAuthorizationUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    // The local Studio worker accepts one request at a time. A Strict Mode
    // setup that is immediately cleaned up must not occupy that slot.
    let retry: ReturnType<typeof setTimeout> | undefined;
    const loadStatus = async () => {
      if (controller.signal.aborted) return;
      try {
        const next = await studioRequest<ProviderStatus>(organization, "provider/status", undefined, controller.signal);
        if (controller.signal.aborted) return;
        setStatus(next);
        setModel(next.model);
        setError(null);
      } catch (err) {
        if (controller.signal.aborted) return;
        const code = err instanceof Error ? err.message : "";
        if (code === "REFUSE_BACKEND_BUSY") {
          // A generation can outlive its tab. Retry only this read, never a probe.
          retry = setTimeout(loadStatus, 3000);
          return;
        }
        setError(explainRefusal(code));
      }
      setBusy(false);
    };
    queueMicrotask(loadStatus);
    return () => {
      clearTimeout(retry);
      controller.abort();
    };
  }, [organization, enabled]);

  const updateConnection = async (
    endpoint: Extract<StudioEndpoint, `provider/${string}`>,
  ) => {
    setBusy(true);
    setError(null);
    try {
      if (endpoint === "provider/login/start") {
        const login = await studioRequest<{ authorization_url: string }>(organization, endpoint, {});
        setStatus((current) => current && {
          ...current,
          available_models: [],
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
          : endpoint === "provider/configure" ? { model } : {};
        const next = await studioRequest<ProviderStatus>(organization, endpoint, payload);
        setStatus(next);
        setModel(next.model);
        if (!next.login_pending) setAuthorizationUrl(null);
      }
    } catch (err) {
      setError(explainRefusal(err instanceof Error ? err.message : String(err)));
    } finally {
      setBusy(false);
    }
  };

  const executionPermitted = Boolean(
    enabled && !busy && !error && !status?.login_pending && status?.states.execution_permitted &&
    model === status.model && status.available_models?.includes(model),
  );
  return { status, model, setModel, authorizationUrl, busy, error, updateConnection, executionPermitted };
}

type ConnectionSetup = ReturnType<typeof useCodexSetup>;

export function CodexModelPicker({
  setup,
  disabled,
}: {
  setup: ConnectionSetup;
  disabled: boolean;
}) {
  const { status, model, setModel, updateConnection, busy } = setup;
  const models = status?.available_models ?? [];
  const unavailableSelection = model && !models.includes(model);
  const selectionDisabled = disabled || busy || status?.login_pending;
  return (
    <div className="flex flex-wrap items-end gap-2 text-xs">
      <label className="flex flex-col gap-1">
        <span className="font-medium text-secondary">Codex model</span>
        <select
          value={model}
          onChange={(event) => setModel(event.target.value)}
          disabled={selectionDisabled || models.length === 0}
          className="rounded-control border border-border bg-page px-2.5 py-1.5"
        >
          <option value="" disabled>{models.length ? "Choose a model" : "No models available"}</option>
          {unavailableSelection && <option value={model} disabled>{model} (unavailable)</option>}
          {models.map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
      </label>
      <button type="button" className={buttonClass}
        disabled={selectionDisabled || !models.includes(model) || model === status?.model}
        onClick={() => void updateConnection("provider/configure")}>Save model</button>
      <button type="button" className={buttonClass}
        disabled={selectionDisabled || !models.includes(model) || model !== status?.model || !status?.states.model_available}
        onClick={() => void updateConnection("provider/test")}>Run live probe</button>
    </div>
  );
}

export function CodexSetup({
  setup,
  authoringBusy,
  showModelPicker,
}: {
  setup: ConnectionSetup;
  authoringBusy: boolean;
  showModelPicker: boolean;
}) {
  const { status, authorizationUrl, busy, error, updateConnection, executionPermitted } = setup;
  const states = status?.states;
  const statusRows = [
    ["Installed", states?.installed === undefined ? "Unknown" : states.installed ? "Yes" : "Unavailable"],
    ["Signed in", status?.login_pending ? "Pending" : states?.signed_in ? "Yes" : "Unverified"],
    ["Model available", states?.model_available ? "Yes" : "Unverified"],
    ["Live probe", states?.probe ?? "Unverified"],
    ["Execution permitted", executionPermitted ? "Yes" : "Blocked"],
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
        {showModelPicker && <CodexModelPicker setup={setup} disabled={disabled} />}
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
