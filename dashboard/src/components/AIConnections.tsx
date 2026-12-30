import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Settings2, X } from "lucide-react";
import { GeminiSetup } from "./GeminiSetup";
import { studioRequest, type StudioEndpoint } from "@/lib/studioRequest";
import {
  billingNote, claudeCodeState, exactSelection, modelLabel, managedKey, managedProviders, providerError, providerNames, sampleCost, sourceLabel, verifiedAuthorizationUrl,
  type ModelCatalog, type ManagedProvider, type ProviderConnection,
} from "@/lib/modelSelection";

const button = "rr-focus inline-flex items-center gap-1.5 rounded-control border border-border bg-page px-2.5 py-1.5 text-xs font-medium hover:bg-surface-subtle disabled:opacity-50";
type Command = Extract<StudioEndpoint, "provider/catalog" | "provider/default" | "provider/test" | "provider/gemini/setup" |
  "provider/login/start" | "provider/login/poll" | "provider/login/cancel" | "provider/disconnect">;
type ConnectionState = {
  catalog: ModelCatalog | null;
  busy: boolean;
  error: string | null;
  notice: string | null;
  urls: Partial<Record<ManagedProvider, string>>;
};
const emptyState: ConnectionState = { catalog: null, busy: true, error: null, notice: null, urls: {} };

export function useAIConnections(organization: string, enabled: boolean) {
  const scope = useRef<{ organization: string; controller: AbortController; running: boolean }>(null);
  const [snapshot, setSnapshot] = useState({ organization, ...emptyState });

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const active = { organization, controller, running: true };
    scope.current = active;
    setSnapshot({ organization, ...emptyState });
    let retry: ReturnType<typeof setTimeout> | undefined;
    const readCatalog = async () => {
      if (controller.signal.aborted) return;
      try {
        const catalog = await studioRequest<ModelCatalog>(organization, "provider/catalog", undefined, controller.signal);
        if (!controller.signal.aborted) setSnapshot({ organization, ...emptyState, catalog, busy: false });
      } catch (error) {
        if (!controller.signal.aborted && error instanceof Error && error.message === "REFUSE_BACKEND_BUSY") {
          // A different pane can already own the serial worker. Only retry this read.
          retry = setTimeout(readCatalog, 3000);
          return;
        }
        if (!controller.signal.aborted) setSnapshot({
          organization, ...emptyState, busy: false, error: connectionError(error),
        });
      }
      active.running = false;
    };
    queueMicrotask(readCatalog);
    return () => {
      clearTimeout(retry);
      controller.abort();
    };
  }, [organization, enabled]);

  const update = useCallback(async (command: Command, payload?: object, provider?: ManagedProvider) => {
    const current = scope.current;
    if (!enabled || !current || current.organization !== organization || current.running || current.controller.signal.aborted) return;
    const { signal } = current.controller;
    current.running = true;
    setSnapshot(state => ({ ...state, busy: true, error: null, notice: null }));
    let error: string | null = null;
    let notice: string | null = null;
    let url: string | undefined;
    // Open in the click handler so the browser can apply its popup policy.
    // Only navigate after validating the server-supplied provider origin.
    let popup: Window | null = null;
    if (command === "provider/login/start") {
      try {
        popup = window.open("about:blank", "_blank");
        if (popup) {
          popup.opener = null;
          popup.document.title = "RealityRode";
          popup.document.body.textContent = "Opening sign-in…";
        }
      } catch { popup = null; }
    }
    try {
      if (command !== "provider/catalog") {
        const result = await studioRequest<{ authorization_url?: string; login_pending?: boolean }>(organization, command, payload, signal);
        signal.throwIfAborted();
        if (command === "provider/login/start" && provider) {
          url = verifiedAuthorizationUrl(provider, result.authorization_url ?? "");
          if (popup && !popup.closed) popup.location.replace(url);
        } else if (command === "provider/login/poll" && result.login_pending) {
          current.running = false;
          setSnapshot(state => ({ ...state, busy: false }));
          return;
        } else if (command === "provider/gemini/setup") {
          notice = "Gemini is ready. Link your Google account to list models.";
        } else if (command === "provider/test") {
          notice = "Model test passed.";
        } else if (command === "provider/default") {
          notice = "Organization default updated.";
        }
      }
    } catch (reason) {
      popup?.close();
      if (!signal.aborted && command === "provider/login/poll" &&
          reason instanceof Error && reason.message === "REFUSE_BACKEND_BUSY") {
        // A concurrent generation owns the worker. Keep the login and retry
        // only the status check once the worker can receive it.
        current.running = false;
        setSnapshot(state => ({ ...state, busy: false }));
        return;
      }
      error = connectionError(reason, provider);
    }
    try {
      signal.throwIfAborted();
      const catalog = await studioRequest<ModelCatalog>(organization, "provider/catalog", undefined, signal);
      if (signal.aborted) return;
      setSnapshot(state => {
        const urls = { ...state.urls };
        if (provider && url) urls[provider] = url;
        for (const id of managedProviders) {
          if (!catalog.providers.some(connection => connection.provider === id && connection.login_pending)) delete urls[id];
        }
        return { organization, catalog, busy: false, urls, error, notice };
      });
    } catch (reason) {
      if (!signal.aborted) setSnapshot(state => ({
        ...state, catalog: null, busy: false, error: error ?? connectionError(reason),
      }));
    } finally {
      current.running = false;
    }
  }, [enabled, organization]);

  const state = enabled && snapshot.organization === organization ? snapshot : emptyState;
  const lastPoll = useRef<ManagedProvider | null>(null);
  useEffect(() => {
    // Keep a sign-in going when the user closes the settings dialog to type.
    // Each pane polls only its own logins, one provider at a time.
    if (state.busy || state.error || !state.catalog) return;
    const pending = state.catalog.providers.filter(item => item.login_pending && state.urls[item.provider]);
    const next = pending.find(item => item.provider !== lastPoll.current) ?? pending[0];
    if (!next) return;
    const check = () => {
      if (document.hidden) return;
      lastPoll.current = next.provider;
      void update("provider/login/poll", { provider: next.provider }, next.provider);
    };
    const timer = setTimeout(check, 4500);
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [state, update]);
  return { ...state, organization, update };
}

function connectionError(reason: unknown, provider?: ManagedProvider) {
  const message = reason instanceof Error ? reason.message : "";
  return providerError(message, provider) ??
    (message === "The provider returned an unsupported sign-in address." ? message
      : "Studio could not check this connection. Refresh status and try again.");
}

export type AIConnectionState = ReturnType<typeof useAIConnections>;

function TerminalCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState<boolean | null>(null);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
    } catch { setCopied(false); }
  };
  return <div className="flex flex-wrap items-center gap-2">
    <code className="select-all rounded-control border border-border bg-page px-2 py-1 font-mono text-fg">{command}</code>
    <button type="button" className={button + " text-fg"} onClick={() => void copy()}>Copy command</button>
    <span role="status" className="text-secondary">{copied ? "Copied" : copied === false ? "Couldn’t copy. Select the command and copy it." : ""}</span>
  </div>;
}

function ProviderCard({ provider, connection, setup }: {
  provider: ManagedProvider;
  connection?: ProviderConnection;
  setup: AIConnectionState;
}) {
  const [picked, setPicked] = useState("");
  const manual = provider === "claude-code";
  const claudeCode = provider === "claude-local" ? claudeCodeState(connection) : undefined;
  const models = connection && (manual ? connection.handoff : connection.signed_in && !connection.login_pending)
    ? connection.models : [];
  const model = models.find(candidate => managedKey(candidate, candidate.revision) === picked);
  const currentDefault = setup.catalog?.default;
  const isDefault = model && currentDefault?.provider === model.provider && currentDefault.model === model.model;
  const pending = connection?.login_pending;
  const status = claudeCode ? (setup.busy && !connection ? "Checking…" : claudeCode.label) : !connection ? "Status unavailable" : manual ? "No setup needed" : pending ? "Waiting for sign-in" : !connection.installed ? "Setup required"
    : connection.signed_in ? "Connected" : "Signed out";
  const unavailable = setup.busy || !connection?.installed || connection.refusal === "REFUSE_GEMINI_SESSION";
  const account = provider === "gemini" ? "Google" : "ChatGPT";
  return <section className="space-y-2 rounded-control border border-border p-3">
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h3 className="text-sm font-semibold">{providerNames[provider]}</h3>
      <p className="text-xs text-secondary">{status}</p>
    </div>
    <p className="text-xs leading-5 text-secondary">
      {manual ? <>Use Claude in your browser or app. Copy the prompt we prepare, send it in Claude and paste the reply back here. Choose the same model in Claude if available. <a className="underline" target="_blank" rel="noopener noreferrer" href="https://claude.ai/">Open Claude</a></>
        : claudeCode ? <>Studio drafts through Claude Code on this computer and shows the result here. Sign in and out with Claude Code itself. {billingNote(connection)}</>
        : provider === "gemini"
        ? "Use an eligible Google account. Requests use the configured Cloud project’s Gemini quota. Use this tab until access expires or the dashboard restarts."
        : "Uses the local Codex App Server and your ChatGPT account."}
    </p>
    {claudeCode?.next && !setup.busy && <div className="space-y-1 text-xs leading-5 text-warn">
      <p>{claudeCode.next}</p>
      {claudeCode.command && <TerminalCommand key={claudeCode.command} command={claudeCode.command} />}
      {claudeCode.install && <a className={button + " text-fg"} target="_blank" rel="noopener noreferrer"
        href="https://code.claude.com/docs/en/setup">Installation guide</a>}
    </div>}
    {!manual && !claudeCode && connection && !connection.installed && (provider !== "gemini"
      ? <p className="text-xs leading-5 text-warn">Ask the desktop owner to install the supported Codex CLI, then refresh status.</p>
      : connection.client_managed || connection.refusal === "REFUSE_GEMINI_CONFIG"
        ? <p className="text-xs leading-5 text-warn">{providerError("REFUSE_GEMINI_CONFIG")}</p>
        : <GeminiSetup setup={setup} />)}
    {!claudeCode && connection?.refusal && connection.installed && !pending && connection.refusal !== "REFUSE_SIGNED_OUT" &&
      <p className="text-xs text-warn">{providerError(connection.refusal) ?? "Check this provider’s connection and refresh status."}</p>}
    <div className="flex flex-wrap items-center gap-2">
      {manual || claudeCode ? null : pending ? <>
        {setup.urls[provider] && <a className={button} href={setup.urls[provider]} target="_blank" rel="noopener noreferrer">
          Open {provider === "gemini" ? "Google" : "ChatGPT"} sign-in
        </a>}
        <button className={button} type="button" disabled={setup.busy}
          onClick={() => void setup.update("provider/login/poll", { provider }, provider)}>Check sign-in</button>
        <button className={button} type="button" disabled={setup.busy}
          onClick={() => void setup.update("provider/login/cancel", { provider }, provider)}>Cancel sign-in</button>
      </> : connection?.installed && <>
        <button className={button} type="button" disabled={unavailable}
          onClick={() => void setup.update("provider/login/start", { provider }, provider)}>
          {connection.signed_in ? "Reconnect" : `Link ${account} account`}
        </button>
        {connection?.signed_in && <button className={button} type="button" disabled={setup.busy}
          onClick={() => void setup.update("provider/disconnect", { provider }, provider)}>Disconnect</button>}
      </>}
    </div>
    {(manual || connection?.signed_in) && !pending && (models.length ? <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-0 flex-col gap-1 text-xs font-medium">
          {manual || claudeCode ? "Claude" : provider === "gemini" ? "Gemini" : "Codex"} model
          <select className="rr-focus max-w-full rounded-control border border-border bg-page p-1.5"
            value={model ? picked : ""} onChange={event => setPicked(event.target.value)} disabled={setup.busy}>
            <option value="" disabled>Choose a model</option>
            {models.map(item => <option key={managedKey(item, item.revision)} value={managedKey(item, item.revision)}>
              {modelLabel(item)}{item.verified ? " · Tested" : ""}
            </option>)}
          </select>
        </label>
        {!manual && <button className={button} type="button" disabled={setup.busy || !model}
          onClick={() => model && void setup.update("provider/test", exactSelection(model), provider)}>Test model</button>}
        <button className={button} type="button" disabled={setup.busy || !model || isDefault}
          onClick={() => model && void setup.update("provider/default", exactSelection(model), provider)}>Make default</button>
      </div>
      {!manual && <p className="text-xs text-secondary">Testing sends a small sample request that {claudeCode ? sampleCost(connection) : "may use quota"}.</p>}
    </div> : <p className="text-xs text-secondary">No eligible models are available. Refresh status after checking this account’s access.</p>)}
  </section>;
}

export function AIConnections({ setup }: { setup: AIConnectionState }) {
  return <div className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-xs text-secondary">Models for Studio drafting, project setup and Shadowing.</p>
      <button type="button" className={button} disabled={setup.busy}
        onClick={() => void setup.update("provider/catalog")}>Refresh status</button>
    </div>
    <p className="text-xs leading-5 text-secondary">
      Connections are shared across organizations on this desktop. Each organization has its own default model.
      Disconnecting here leaves managed workflow execution available separately.
    </p>
    {setup.busy && <p role="status" className="text-xs text-secondary">Checking AI connections…</p>}
    {setup.error && <p role="alert" className="text-xs text-warn">{setup.error}</p>}
    {setup.notice && <p role="status" className="text-xs text-secondary">{setup.notice}</p>}
    {setup.catalog?.default && <div className="flex flex-wrap items-center gap-2 text-xs">
      <p>Organization default · {sourceLabel(setup.catalog.default)}</p>
      <button className={button} type="button" disabled={setup.busy}
        onClick={() => void setup.update("provider/default", {})}>Clear default</button>
    </div>}
    <div className="grid gap-3">
      {managedProviders.map(provider => <ProviderCard key={provider} provider={provider}
        connection={setup.catalog?.providers.find(item => item.provider === provider)} setup={setup} />)}
    </div>
  </div>;
}

export function AIConnectionsShortcut({ setup, disabled }: { setup: AIConnectionState; disabled: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const title = useId();
  return <>
    <button type="button" className={button} disabled={disabled} onClick={() => {
      setOpen(true);
      dialog.current?.showModal();
    }}>
      <Settings2 size={14} aria-hidden="true" /> AI settings
    </button>
    <dialog ref={dialog} aria-labelledby={title} onClose={() => setOpen(false)} onCancel={event => event.stopPropagation()}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(34rem,calc(100vw-2rem))] overflow-auto rounded-xl border border-border bg-surface p-4 text-fg shadow-xl backdrop:bg-black/40">
      <header className="mb-3 flex items-center justify-between gap-2">
        <h2 id={title} className="text-base font-semibold">Settings · AI connections</h2>
        <button type="button" className={button} aria-label="Close AI connections" onClick={() => dialog.current?.close()}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      {open && <AIConnections setup={setup} />}
    </dialog>
  </>;
}
